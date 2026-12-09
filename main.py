import asyncio
import ipaddress
import json
import logging
import os
import subprocess
import re
import ast
import shutil
import signal
from typing import Dict, Any, Optional, List, Tuple
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request, status
from fastapi.responses import JSONResponse
from openai import AsyncAzureOpenAI
from pydantic import BaseModel
from dotenv import load_dotenv
import mimetypes
import secrets
import tempfile
import threading
import time

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Deep Agent Backend", version="2.0.0")

# Access control. The API can read/write any file and run shell commands, so:
# - DEEP_AGENT_API_TOKEN set: every request except PUBLIC_PATHS needs "Authorization: Bearer <token>"
#   (REST) or "?token=<token>" / the same header (WebSocket).
# - no token: only loopback clients addressing the server by a loopback host name are served
#   (blocks LAN access, a published Docker port and DNS rebinding).
# - always: requests carrying a browser Origin header must come from an allowed origin
#   (loopback origins + DEEP_AGENT_ALLOWED_ORIGINS). Browsers do not apply CORS to WebSockets
#   and send some cross-site POSTs without a preflight, so without this any web page could drive the agent.
API_TOKEN = os.getenv("DEEP_AGENT_API_TOKEN") or None
ALLOWED_ORIGINS = {
    origin.strip().rstrip("/").lower()
    for origin in os.getenv("DEEP_AGENT_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
}
PUBLIC_PATHS = {"/", "/health"}


def _token_ok(provided: Optional[str]) -> bool:
    if API_TOKEN is None:
        return True
    return provided is not None and secrets.compare_digest(provided.encode(), API_TOKEN.encode())


def _bearer(header_value: Optional[str]) -> Optional[str]:
    if header_value and header_value.lower().startswith("bearer "):
        return header_value[7:].strip()
    return None


def _is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    host = host.strip().lower().strip("[]")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_header_name(value: Optional[str]) -> Optional[str]:
    """Host name from a Host header: 'localhost:8000', '[::1]:8000', '127.0.0.1'."""
    if not value:
        return None
    try:
        return urlsplit("//" + value.strip()).hostname
    except ValueError:
        return None


def _origin_ok(origin: Optional[str]) -> bool:
    if origin is None:
        return True  # non-browser clients (curl, python websockets) do not send Origin
    normalized = origin.strip().rstrip("/").lower()
    if normalized in ALLOWED_ORIGINS:
        return True
    try:
        parsed = urlsplit(normalized)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and _is_loopback(parsed.hostname)


def _access_error(client_host: Optional[str], host_header: Optional[str], origin: Optional[str],
                  token: Optional[str], public: bool = False) -> Optional[Tuple[int, str]]:
    """Return (status, detail) when the request must be rejected, None when it is allowed."""
    if not _origin_ok(origin):
        return status.HTTP_403_FORBIDDEN, "Origin not allowed"
    if public:
        return None
    if API_TOKEN is None:
        if not (_is_loopback(client_host) and _is_loopback(_host_header_name(host_header))):
            return status.HTTP_403_FORBIDDEN, "Local access only; set DEEP_AGENT_API_TOKEN to allow remote clients"
        return None
    if not _token_ok(token):
        return status.HTTP_401_UNAUTHORIZED, "Unauthorized"
    return None


@app.middleware("http")
async def require_token(request: Request, call_next):
    error = _access_error(
        request.client.host if request.client else None,
        request.headers.get("host"),
        request.headers.get("origin"),
        _bearer(request.headers.get("authorization")),
        public=request.url.path in PUBLIC_PATHS,
    )
    if error:
        return JSONResponse(status_code=error[0], content={"detail": error[1]})
    return await call_next(request)


class _RedactTokenFilter(logging.Filter):
    """Keep '?token=...' (WebSocket auth) out of uvicorn access/error logs."""

    _pattern = re.compile(r"(token=)[^&\s\"']+", re.IGNORECASE)

    def _redact(self, value):
        return self._pattern.sub(r"\1***", value) if isinstance(value, str) else value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._redact(arg) for arg in record.args)
        return True


for _logger_name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_logger_name).addFilter(_RedactTokenFilter())

# Initialize Azure OpenAI
def get_azure_openai_client():
    """Initialize Azure OpenAI client with proper error handling"""
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    
    if not api_key or not endpoint:
        logger.warning("Azure OpenAI credentials not found. Using mock client for testing.")
        return None
    
    return AsyncAzureOpenAI(
        api_key=api_key,
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-15-preview"),
        azure_endpoint=endpoint
    )

client = get_azure_openai_client()

# Request/Response Models
class CodeAnalysisRequest(BaseModel):
    code: str
    language: str
    context: Optional[str] = None

class CodeGenerationRequest(BaseModel):
    description: str
    language: str
    context: Optional[str] = None
    existing_code: Optional[str] = None

class TestGenerationRequest(BaseModel):
    code: str
    language: str
    test_framework: Optional[str] = None

class RefactoringRequest(BaseModel):
    code: str
    language: str
    refactoring_type: str

class FileReadRequest(BaseModel):
    file_path: str
    encoding: Optional[str] = "utf-8"

class FileWriteRequest(BaseModel):
    file_path: str
    content: str
    encoding: Optional[str] = "utf-8"
    backup: Optional[bool] = True

class SearchRequest(BaseModel):
    pattern: str
    file_path: Optional[str] = None
    directory: Optional[str] = None
    case_sensitive: Optional[bool] = False
    regex: Optional[bool] = False

class ReplaceRequest(BaseModel):
    file_path: str
    old_text: str
    new_text: str
    count: Optional[int] = -1
    backup: Optional[bool] = True

class TerminalRequest(BaseModel):
    command: str
    working_directory: Optional[str] = None
    timeout: Optional[int] = 30

class PlanningRequest(BaseModel):
    task: str
    context: Optional[str] = None
    constraints: Optional[List[str]] = None

class AgentResponse(BaseModel):
    success: bool
    message: str
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

DEFAULT_COMMAND_TIMEOUT = 30
MAX_COMMAND_TIMEOUT = int(os.getenv("DEEP_AGENT_MAX_COMMAND_TIMEOUT", "600"))
MAX_COMMAND_OUTPUT_CHARS = 200_000


def _decode_output(raw: bytes) -> str:
    """Decode command output without failing on non-UTF-8 bytes; cap the size returned to the client."""
    text = raw.decode("utf-8", errors="replace")
    if len(text) > MAX_COMMAND_OUTPUT_CHARS:
        return text[:MAX_COMMAND_OUTPUT_CHARS] + "\n[output truncated]"
    return text


def _kill_process_tree(process) -> None:
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass


class DeepAgent:
    def __init__(self):
        self.client = client
        self.workspace_root = Path(os.getenv("DEEP_AGENT_WORKSPACE", "/workspace"))
        self.temp_dir = Path(tempfile.gettempdir()) / "deep_agent"
        self.temp_dir.mkdir(exist_ok=True)
        
    def _check_client(self):
        """Check if Azure OpenAI client is available"""
        if self.client is None:
            raise Exception("Azure OpenAI client not initialized. Please check your environment variables.")
        
    # File Operations
    async def read_file(self, request: FileReadRequest) -> AgentResponse:
        """Read file content"""
        try:
            file_path = Path(request.file_path)
            if not file_path.exists():
                return AgentResponse(
                    success=False,
                    message="File not found",
                    error=f"File {file_path} does not exist"
                )
            
            with open(file_path, 'r', encoding=request.encoding) as f:
                content = f.read()
            
            return AgentResponse(
                success=True,
                message="File read successfully",
                data={
                    "content": content,
                    "file_path": str(file_path),
                    "size": len(content),
                    "lines": len(content.splitlines())
                }
            )
        except Exception as e:
            logger.error(f"Error reading file: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to read file",
                error=str(e)
            )
    
    async def write_file(self, request: FileWriteRequest) -> AgentResponse:
        """Write content to file"""
        try:
            file_path = Path(request.file_path)
            
            # Create backup if requested
            if request.backup and file_path.exists():
                backup_path = file_path.with_suffix(file_path.suffix + '.backup')
                shutil.copy2(file_path, backup_path)
            
            # Create directory if it doesn't exist
            file_path.parent.mkdir(parents=True, exist_ok=True)
            
            with open(file_path, 'w', encoding=request.encoding) as f:
                f.write(request.content)
            
            return AgentResponse(
                success=True,
                message="File written successfully",
                data={
                    "file_path": str(file_path),
                    "size": len(request.content),
                    "lines": len(request.content.splitlines())
                }
            )
        except Exception as e:
            logger.error(f"Error writing file: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to write file",
                error=str(e)
            )
    
    async def list_directory(self, directory: str = None) -> AgentResponse:
        """List directory contents"""
        try:
            dir_path = Path(directory) if directory else self.workspace_root
            
            if not dir_path.exists():
                return AgentResponse(
                    success=False,
                    message="Directory not found",
                    error=f"Directory {dir_path} does not exist"
                )
            
            items = []
            for item in dir_path.iterdir():
                items.append({
                    "name": item.name,
                    "path": str(item),
                    "is_file": item.is_file(),
                    "is_directory": item.is_dir(),
                    "size": item.stat().st_size if item.is_file() else None,
                    "modified": item.stat().st_mtime
                })
            
            return AgentResponse(
                success=True,
                message="Directory listed successfully",
                data={
                    "directory": str(dir_path),
                    "items": items,
                    "count": len(items)
                }
            )
        except Exception as e:
            logger.error(f"Error listing directory: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to list directory",
                error=str(e)
            )
    
    # Search Operations
    async def search_text(self, request: SearchRequest) -> AgentResponse:
        """Search for text in files"""
        try:
            pattern = request.pattern
            if not request.regex:
                pattern = re.escape(pattern)
            
            flags = 0 if request.case_sensitive else re.IGNORECASE
            regex = re.compile(pattern, flags)
            
            results = []
            search_paths = []
            
            if request.file_path:
                search_paths = [Path(request.file_path)]
            elif request.directory:
                search_paths = list(Path(request.directory).rglob("*"))
            else:
                search_paths = list(self.workspace_root.rglob("*"))
            
            for file_path in search_paths:
                if file_path.is_file():
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                            matches = list(regex.finditer(content))
                            
                            if matches:
                                file_results = []
                                for match in matches:
                                    line_num = content[:match.start()].count('\n') + 1
                                    line_start = content.rfind('\n', 0, match.start()) + 1
                                    line_end = content.find('\n', match.end())
                                    if line_end == -1:
                                        line_end = len(content)
                                    line_content = content[line_start:line_end]
                                    
                                    file_results.append({
                                        "match": match.group(),
                                        "line_number": line_num,
                                        "line_content": line_content,
                                        "start": match.start(),
                                        "end": match.end()
                                    })
                                
                                results.append({
                                    "file_path": str(file_path),
                                    "matches": file_results,
                                    "match_count": len(file_results)
                                })
                    except (UnicodeDecodeError, PermissionError):
                        continue
            
            return AgentResponse(
                success=True,
                message="Search completed",
                data={
                    "pattern": request.pattern,
                    "results": results,
                    "total_matches": sum(r["match_count"] for r in results)
                }
            )
        except Exception as e:
            logger.error(f"Error searching text: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to search text",
                error=str(e)
            )
    
    # Replace Operations
    async def replace_text(self, request: ReplaceRequest) -> AgentResponse:
        """Replace text in file"""
        try:
            file_path = Path(request.file_path)
            
            if not file_path.exists():
                return AgentResponse(
                    success=False,
                    message="File not found",
                    error=f"File {file_path} does not exist"
                )
            
            if not request.old_text:
                # str.replace("", x) inserts x between every character of the file
                return AgentResponse(
                    success=False,
                    message="Invalid replace request",
                    error="old_text must not be empty"
                )

            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()

            occurrences = content.count(request.old_text)
            limit = request.count if request.count is not None and request.count >= 0 else -1
            replacements_made = occurrences if limit < 0 else min(limit, occurrences)

            if replacements_made > 0:
                # Create backup if requested (only when the file actually changes)
                if request.backup:
                    backup_path = file_path.with_suffix(file_path.suffix + '.backup')
                    shutil.copy2(file_path, backup_path)

                new_content = content.replace(request.old_text, request.new_text, limit)
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(new_content)
            
            return AgentResponse(
                success=True,
                message="Text replaced successfully",
                data={
                    "file_path": str(file_path),
                    "replacements_made": replacements_made,
                    "old_text": request.old_text,
                    "new_text": request.new_text
                }
            )
        except Exception as e:
            logger.error(f"Error replacing text: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to replace text",
                error=str(e)
            )
    
    # Terminal Operations
    async def execute_command(self, request: TerminalRequest) -> AgentResponse:
        """Execute terminal command"""
        try:
            working_dir = Path(request.working_directory) if request.working_directory else self.workspace_root
            
            if not working_dir.exists():
                return AgentResponse(
                    success=False,
                    message="Working directory not found",
                    error=f"Directory {working_dir} does not exist"
                )
            
            timeout = request.timeout if request.timeout is not None else DEFAULT_COMMAND_TIMEOUT
            if timeout <= 0 or timeout > MAX_COMMAND_TIMEOUT:
                return AgentResponse(
                    success=False,
                    message="Invalid timeout",
                    error=f"timeout must be between 1 and {MAX_COMMAND_TIMEOUT} seconds"
                )

            # Own process group (POSIX) so a timeout kills the whole tree, not only the shell
            process = await asyncio.create_subprocess_shell(
                request.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=working_dir,
                start_new_session=(os.name == "posix"),
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                _kill_process_tree(process)
                await process.wait()
                return AgentResponse(
                    success=False,
                    message="Command timed out",
                    error=f"Command exceeded timeout of {timeout} seconds"
                )

            return AgentResponse(
                success=process.returncode == 0,
                message="Command executed",
                data={
                    "command": request.command,
                    "return_code": process.returncode,
                    "stdout": _decode_output(stdout),
                    "stderr": _decode_output(stderr),
                    "working_directory": str(working_dir)
                }
            )
        except Exception as e:
            logger.error(f"Error executing command: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to execute command",
                error=str(e)
            )
    
    # Planning and Thinking
    async def plan_task(self, request: PlanningRequest) -> AgentResponse:
        """Plan a complex task with step-by-step breakdown"""
        try:
            self._check_client()
            constraints_text = "\n".join(request.constraints) if request.constraints else "No specific constraints"
            
            system_prompt = f"""You are an expert project planner and software architect. Create a detailed plan for the following task:

Task: {request.task}
Context: {request.context or "No additional context provided"}
Constraints: {constraints_text}

Provide a comprehensive plan with:
1. Task breakdown into subtasks
2. Dependencies between subtasks
3. Estimated effort for each subtask
4. Required resources and tools
5. Risk assessment
6. Success criteria
7. Timeline estimation
8. Alternative approaches

Format the response as a structured JSON with clear sections."""
            
            response = await self.client.chat.completions.create(
                model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4"),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Create a detailed plan for this task."}
                ],
                temperature=0.2
            )
            
            plan = response.choices[0].message.content
            
            return AgentResponse(
                success=True,
                message="Task planning completed",
                data={"plan": plan}
            )
        except Exception as e:
            logger.error(f"Error in task planning: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to plan task",
                error=str(e)
            )
    
    # Mock and Simulation
    async def create_mock(self, mock_type: str, data: Dict[str, Any]) -> AgentResponse:
        """Create mock data or services for testing"""
        try:
            if mock_type == "api_response":
                mock_data = {
                    "status_code": data.get("status_code", 200),
                    "headers": data.get("headers", {}),
                    "body": data.get("body", {}),
                    "delay": data.get("delay", 0)
                }
            elif mock_type == "database":
                mock_data = {
                    "tables": data.get("tables", []),
                    "records": data.get("records", []),
                    "relationships": data.get("relationships", [])
                }
            elif mock_type == "file_system":
                mock_data = {
                    "files": data.get("files", []),
                    "directories": data.get("directories", []),
                    "permissions": data.get("permissions", {})
                }
            else:
                mock_data = data
            
            # Save mock to temporary file
            mock_file = self.temp_dir / f"mock_{mock_type}_{int(time.time())}.json"
            with open(mock_file, 'w') as f:
                json.dump(mock_data, f, indent=2)
            
            return AgentResponse(
                success=True,
                message="Mock created successfully",
                data={
                    "mock_type": mock_type,
                    "mock_data": mock_data,
                    "mock_file": str(mock_file)
                }
            )
        except Exception as e:
            logger.error(f"Error creating mock: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to create mock",
                error=str(e)
            )
        
    # Code Analysis (Enhanced)
    async def analyze_code(self, request: CodeAnalysisRequest) -> AgentResponse:
        """Analyze code for issues, patterns, and suggestions"""
        try:
            self._check_client()
            system_prompt = f"""You are an expert code analyzer. Analyze the following {request.language} code and provide:
1. Code quality assessment
2. Potential bugs or issues
3. Performance improvements
4. Best practices recommendations
5. Security concerns
6. Code structure analysis
7. Dependencies and imports analysis
8. Complexity metrics

Code to analyze:
```{request.language}
{request.code}
```

Context: {request.context or "No additional context provided"}

Provide a detailed analysis in JSON format with sections for quality, bugs, performance, best_practices, security, structure, dependencies, and complexity."""
            
            response = await self.client.chat.completions.create(
                model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4"),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Please analyze this code thoroughly."}
                ],
                temperature=0.1
            )
            
            analysis = response.choices[0].message.content
            
            return AgentResponse(
                success=True,
                message="Code analysis completed",
                data={"analysis": analysis}
            )
        except Exception as e:
            logger.error(f"Error in code analysis: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to analyze code",
                error=str(e)
            )
    
    # Code Generation (Enhanced)
    async def generate_code(self, request: CodeGenerationRequest) -> AgentResponse:
        """Generate code based on description"""
        try:
            self._check_client()
            # built outside the f-string: a backslash inside an f-string expression is a SyntaxError before Python 3.12
            existing_code_section = (
                f"Existing code to extend/modify:\n```{request.language}\n{request.existing_code}\n```"
                if request.existing_code else ""
            )
            system_prompt = f"""You are an expert {request.language} developer. Generate clean, efficient, and well-documented code based on the description.

Requirements:
- Language: {request.language}
- Description: {request.description}
- Context: {request.context or "No additional context"}

{existing_code_section}

Provide only the code without explanations, wrapped in code blocks. Include proper error handling, documentation, and follow best practices."""
            
            response = await self.client.chat.completions.create(
                model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4"),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Generate the requested code."}
                ],
                temperature=0.1
            )
            
            generated_code = response.choices[0].message.content
            
            return AgentResponse(
                success=True,
                message="Code generated successfully",
                data={"generated_code": generated_code}
            )
        except Exception as e:
            logger.error(f"Error in code generation: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to generate code",
                error=str(e)
            )
    
    # Test Generation (Enhanced)
    async def generate_tests(self, request: TestGenerationRequest) -> AgentResponse:
        """Generate unit tests for the provided code"""
        try:
            self._check_client()
            test_framework = request.test_framework or self._get_default_test_framework(request.language)
            
            system_prompt = f"""You are an expert in writing unit tests. Generate comprehensive unit tests for the following {request.language} code.

Code to test:
```{request.language}
{request.code}
```

Test framework: {test_framework}

Requirements:
- Cover all functions/methods
- Test edge cases and error conditions
- Use descriptive test names
- Include setup and teardown if needed
- Mock external dependencies
- Test both positive and negative scenarios
- Include performance tests if applicable

Provide only the test code without explanations."""
            
            response = await self.client.chat.completions.create(
                model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4"),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Generate comprehensive unit tests."}
                ],
                temperature=0.1
            )
            
            test_code = response.choices[0].message.content
            
            return AgentResponse(
                success=True,
                message="Tests generated successfully",
                data={"test_code": test_code, "test_framework": test_framework}
            )
        except Exception as e:
            logger.error(f"Error in test generation: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to generate tests",
                error=str(e)
            )
    
    # Refactoring (Enhanced)
    async def refactor_code(self, request: RefactoringRequest) -> AgentResponse:
        """Refactor code based on the specified type"""
        try:
            self._check_client()
            system_prompt = f"""You are an expert code refactoring specialist. Refactor the following {request.language} code for: {request.refactoring_type}

Original code:
```{request.language}
{request.code}
```

Refactoring type: {request.refactoring_type}

Requirements:
- Maintain functionality
- Improve code quality and readability
- Follow best practices and design patterns
- Add proper documentation and comments
- Optimize performance if applicable
- Improve error handling
- Make code more maintainable and testable

Provide the refactored code with a brief explanation of changes made."""
            
            response = await self.client.chat.completions.create(
                model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4"),
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Refactor this code according to the specified type."}
                ],
                temperature=0.1
            )
            
            refactored_code = response.choices[0].message.content
            
            return AgentResponse(
                success=True,
                message="Code refactored successfully",
                data={"refactored_code": refactored_code, "refactoring_type": request.refactoring_type}
            )
        except Exception as e:
            logger.error(f"Error in code refactoring: {str(e)}")
            return AgentResponse(
                success=False,
                message="Failed to refactor code",
                error=str(e)
            )
    
    def _get_default_test_framework(self, language: str) -> str:
        """Get default test framework for language"""
        frameworks = {
            "python": "pytest",
            "javascript": "jest",
            "typescript": "jest",
            "java": "junit",
            "csharp": "nunit",
            "go": "testing",
            "rust": "cargo test",
            "php": "phpunit",
            "ruby": "rspec"
        }
        return frameworks.get(language.lower(), "pytest")

# Initialize agent
agent = DeepAgent()

# WebSocket connection manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"New WebSocket connection. Total connections: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        logger.info(f"WebSocket disconnected. Total connections: {len(self.active_connections)}")

    async def send_personal_message(self, message: str, websocket: WebSocket):
        try:
            await websocket.send_text(message)
        except Exception as e:
            logger.error(f"Error sending message: {str(e)}")

manager = ConnectionManager()

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    provided = websocket.query_params.get("token") or _bearer(websocket.headers.get("authorization"))
    error = _access_error(
        websocket.client.host if websocket.client else None,
        websocket.headers.get("host"),
        websocket.headers.get("origin"),
        provided,
    )
    if error:
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await handle_websocket_message(websocket, data)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # e.g. a binary frame: receive_text() raises KeyError
        logger.warning(f"Closing WebSocket after unexpected error: {e!r}")
        try:
            await websocket.close(code=1003)
        except Exception:
            pass
    finally:
        manager.disconnect(websocket)

async def handle_websocket_message(websocket: WebSocket, message: str):
    """Handle incoming WebSocket messages"""
    try:
        data = json.loads(message)
        action = data.get("action")
        
        if action == "analyze_code":
            request = CodeAnalysisRequest(**data.get("data", {}))
            response = await agent.analyze_code(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "generate_code":
            request = CodeGenerationRequest(**data.get("data", {}))
            response = await agent.generate_code(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "generate_tests":
            request = TestGenerationRequest(**data.get("data", {}))
            response = await agent.generate_tests(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "refactor_code":
            request = RefactoringRequest(**data.get("data", {}))
            response = await agent.refactor_code(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "read_file":
            request = FileReadRequest(**data.get("data", {}))
            response = await agent.read_file(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "write_file":
            request = FileWriteRequest(**data.get("data", {}))
            response = await agent.write_file(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "list_directory":
            directory = data.get("data", {}).get("directory")
            response = await agent.list_directory(directory)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "search_text":
            request = SearchRequest(**data.get("data", {}))
            response = await agent.search_text(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "replace_text":
            request = ReplaceRequest(**data.get("data", {}))
            response = await agent.replace_text(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "execute_command":
            request = TerminalRequest(**data.get("data", {}))
            response = await agent.execute_command(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "plan_task":
            request = PlanningRequest(**data.get("data", {}))
            response = await agent.plan_task(request)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        elif action == "create_mock":
            mock_type = data.get("data", {}).get("mock_type", "generic")
            mock_data = data.get("data", {}).get("mock_data", {})
            response = await agent.create_mock(mock_type, mock_data)
            await manager.send_personal_message(json.dumps(response.model_dump()), websocket)
            
        else:
            error_response = AgentResponse(
                success=False,
                message="Unknown action",
                error=f"Action '{action}' not supported"
            )
            await manager.send_personal_message(json.dumps(error_response.model_dump()), websocket)
            
    except json.JSONDecodeError:
        error_response = AgentResponse(
            success=False,
            message="Invalid JSON",
            error="Failed to parse message as JSON"
        )
        await manager.send_personal_message(json.dumps(error_response.model_dump()), websocket)
    except Exception as e:
        logger.error(f"Error handling WebSocket message: {str(e)}")
        error_response = AgentResponse(
            success=False,
            message="Internal error",
            error=str(e)
        )
        await manager.send_personal_message(json.dumps(error_response.model_dump()), websocket)

# REST API Endpoints
@app.get("/")
async def root():
    return {"message": "Deep Agent Backend is running", "version": "2.0.0"}

@app.get("/health")
async def health_check():
    return {"status": "healthy", "agent": "ready"}

@app.post("/api/analyze", response_model=AgentResponse)
async def analyze_code_api(request: CodeAnalysisRequest):
    return await agent.analyze_code(request)

@app.post("/api/generate", response_model=AgentResponse)
async def generate_code_api(request: CodeGenerationRequest):
    return await agent.generate_code(request)

@app.post("/api/tests", response_model=AgentResponse)
async def generate_tests_api(request: TestGenerationRequest):
    return await agent.generate_tests(request)

@app.post("/api/refactor", response_model=AgentResponse)
async def refactor_code_api(request: RefactoringRequest):
    return await agent.refactor_code(request)

@app.post("/api/read-file", response_model=AgentResponse)
async def read_file_api(request: FileReadRequest):
    return await agent.read_file(request)

@app.post("/api/write-file", response_model=AgentResponse)
async def write_file_api(request: FileWriteRequest):
    return await agent.write_file(request)

@app.post("/api/list-directory", response_model=AgentResponse)
async def list_directory_api(directory: str = None):
    return await agent.list_directory(directory)

@app.post("/api/search", response_model=AgentResponse)
async def search_text_api(request: SearchRequest):
    return await agent.search_text(request)

@app.post("/api/replace", response_model=AgentResponse)
async def replace_text_api(request: ReplaceRequest):
    return await agent.replace_text(request)

@app.post("/api/execute", response_model=AgentResponse)
async def execute_command_api(request: TerminalRequest):
    return await agent.execute_command(request)

@app.post("/api/plan", response_model=AgentResponse)
async def plan_task_api(request: PlanningRequest):
    return await agent.plan_task(request)

@app.post("/api/mock", response_model=AgentResponse)
async def create_mock_api(mock_type: str, mock_data: Dict[str, Any]):
    return await agent.create_mock(mock_type, mock_data)

if __name__ == "__main__":
    import uvicorn
    # Default to localhost: the API exposes file access and shell execution.
    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))