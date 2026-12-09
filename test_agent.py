import pytest
import asyncio
import json
from unittest.mock import Mock, patch, AsyncMock, mock_open
import sys
import time
from main import (
    DeepAgent, CodeAnalysisRequest, CodeGenerationRequest,
    TestGenerationRequest as GenerateTestsRequest,  # alias: pytest would try to collect a "Test*" class
    RefactoringRequest, FileReadRequest, FileWriteRequest, SearchRequest, 
    ReplaceRequest, TerminalRequest, PlanningRequest
)

class TestDeepAgent:
    def setup_method(self):
        """Setup for each test method"""
        self.agent = DeepAgent()
        self.agent.client = Mock()
        # Mock OpenAI response
        self.mock_choice = Mock()
        self.mock_choice.message.content = '{"quality": "good", "bugs": [], "performance": "optimized"}'
        self.mock_response = Mock()
        self.mock_response.choices = [self.mock_choice]
        self.agent.client.chat.completions.create = AsyncMock(return_value=self.mock_response)
        
    @pytest.mark.asyncio
    async def test_analyze_code_success(self):
        """Test successful code analysis"""
        # Test data
        request = CodeAnalysisRequest(
            code="def hello(): return 'world'",
            language="python",
            context="Simple function"
        )
        
        # Execute
        result = await self.agent.analyze_code(request)
        
        # Assertions
        assert result.success is True
        assert "analysis" in result.data
        assert result.error is None
        self.agent.client.chat.completions.create.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_analyze_code_failure(self):
        """Test code analysis failure"""
        # Mock client to raise exception
        self.agent.client.chat.completions.create = AsyncMock(side_effect=Exception("API Error"))
        
        request = CodeAnalysisRequest(
            code="def hello(): return 'world'",
            language="python"
        )
        
        result = await self.agent.analyze_code(request)
        
        assert result.success is False
        assert "API Error" in result.error
        assert result.data is None
    
    @pytest.mark.asyncio
    async def test_generate_code_success(self):
        """Test successful code generation"""
        self.mock_choice.message.content = "def calculate_sum(a, b):\n    return a + b"
        
        request = CodeGenerationRequest(
            description="Create a function that adds two numbers",
            language="python"
        )
        
        result = await self.agent.generate_code(request)
        
        assert result.success is True
        assert "generated_code" in result.data
        assert "def calculate_sum" in result.data["generated_code"]
    
    @pytest.mark.asyncio
    async def test_generate_tests_success(self):
        """Test successful test generation"""
        self.mock_choice.message.content = "def test_calculate_sum():\n    assert calculate_sum(2, 3) == 5"
        
        request = GenerateTestsRequest(
            code="def calculate_sum(a, b):\n    return a + b",
            language="python",
            test_framework="pytest"
        )
        
        result = await self.agent.generate_tests(request)
        
        assert result.success is True
        assert "test_code" in result.data
        assert result.data["test_framework"] == "pytest"
    
    @pytest.mark.asyncio
    async def test_refactor_code_success(self):
        """Test successful code refactoring"""
        self.mock_choice.message.content = "def calculate_sum(a: int, b: int) -> int:\n    \"\"\"Add two integers.\"\"\"\n    return a + b"
        
        request = RefactoringRequest(
            code="def calculate_sum(a, b):\n    return a + b",
            language="python",
            refactoring_type="optimize"
        )
        
        result = await self.agent.refactor_code(request)
        
        assert result.success is True
        assert "refactored_code" in result.data
        assert result.data["refactoring_type"] == "optimize"
    
    def test_get_default_test_framework(self):
        """Test default test framework selection"""
        assert self.agent._get_default_test_framework("python") == "pytest"
        assert self.agent._get_default_test_framework("javascript") == "jest"
        assert self.agent._get_default_test_framework("java") == "junit"
        assert self.agent._get_default_test_framework("rust") == "cargo test"
        assert self.agent._get_default_test_framework("unknown") == "pytest"
    
    @pytest.mark.asyncio
    async def test_read_file_success(self):
        """Test successful file reading"""
        with patch("builtins.open", mock_open(read_data="test content")):
            with patch("pathlib.Path.exists", return_value=True):
                request = FileReadRequest(file_path="test.py")
                result = await self.agent.read_file(request)
                
                assert result.success is True
                assert "content" in result.data
                assert result.data["content"] == "test content"
    
    @pytest.mark.asyncio
    async def test_read_file_not_found(self):
        """Test file reading when file doesn't exist"""
        with patch("pathlib.Path.exists", return_value=False):
            request = FileReadRequest(file_path="nonexistent.py")
            result = await self.agent.read_file(request)
            
            assert result.success is False
            assert "not found" in result.message.lower()
    
    @pytest.mark.asyncio
    async def test_write_file_success(self):
        """Test successful file writing"""
        with patch("builtins.open", mock_open()):
            with patch("pathlib.Path.parent") as mock_parent:
                mock_parent.mkdir = Mock()
                with patch("pathlib.Path.exists", return_value=False):
                    request = FileWriteRequest(file_path="test.py", content="test content")
                    result = await self.agent.write_file(request)
                    
                    assert result.success is True
                    assert "written successfully" in result.message
    
    @pytest.mark.asyncio
    async def test_list_directory_success(self, tmp_path):
        """Test successful directory listing"""
        (tmp_path / "file1.py").write_text("x = 1")
        (tmp_path / "dir1").mkdir()

        result = await self.agent.list_directory(str(tmp_path))

        assert result.success is True
        assert len(result.data["items"]) == 2
        names = {item["name"] for item in result.data["items"]}
        assert names == {"file1.py", "dir1"}

    @pytest.mark.asyncio
    async def test_search_text_success(self):
        """Test successful text search"""
        with patch("pathlib.Path.rglob") as mock_rglob:
            mock_file = Mock()
            mock_file.is_file.return_value = True
            mock_file.__str__ = Mock(return_value="test.py")
            mock_rglob.return_value = [mock_file]
            
            with patch("builtins.open", mock_open(read_data="def test_function():\n    pass")):
                request = SearchRequest(pattern="test_function")
                result = await self.agent.search_text(request)
                
                assert result.success is True
                assert "results" in result.data
    
    @pytest.mark.asyncio
    async def test_replace_text_success(self):
        """Test successful text replacement"""
        with patch("pathlib.Path.exists", return_value=True):
            with patch("builtins.open", mock_open(read_data="old text")):
                with patch("shutil.copy2"):
                    request = ReplaceRequest(file_path="test.py", old_text="old", new_text="new")
                    result = await self.agent.replace_text(request)
                    
                    assert result.success is True
                    assert "replaced successfully" in result.message
    
    @pytest.mark.asyncio
    async def test_execute_command_success(self, tmp_path):
        """Test successful command execution"""
        request = TerminalRequest(command="echo output", working_directory=str(tmp_path))
        result = await self.agent.execute_command(request)

        assert result.success is True
        assert "executed" in result.message
        assert result.data["stdout"].strip() == "output"

    @pytest.mark.asyncio
    async def test_plan_task_success(self):
        """Test successful task planning"""
        self.mock_choice.message.content = '{"plan": "detailed plan"}'
        
        request = PlanningRequest(task="test task", context="test context")
        result = await self.agent.plan_task(request)
        
        assert result.success is True
        assert "plan" in result.data
        self.agent.client.chat.completions.create.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_create_mock_success(self):
        """Test successful mock creation"""
        with patch("pathlib.Path.mkdir"):
            with patch("builtins.open", mock_open()):
                with patch("json.dump"):
                    result = await self.agent.create_mock("api_response", {"test": "data"})
                    
                    assert result.success is True
                    assert "created successfully" in result.message

class TestCorrectnessFixes:
    """Regression tests for replace_text / execute_command / prompt building."""

    def setup_method(self):
        self.agent = DeepAgent()

    @pytest.mark.asyncio
    async def test_replace_rejects_empty_old_text(self, tmp_path):
        target = tmp_path / "f.txt"
        target.write_text("abc", encoding="utf-8")

        result = await self.agent.replace_text(ReplaceRequest(file_path=str(target), old_text="", new_text="X"))

        assert result.success is False
        assert target.read_text(encoding="utf-8") == "abc"  # str.replace("", "X") would give "XaXbXcX"

    @pytest.mark.asyncio
    async def test_replace_counts_replacements_when_new_text_contains_old_text(self, tmp_path):
        target = tmp_path / "f.txt"
        target.write_text("a b a", encoding="utf-8")

        result = await self.agent.replace_text(
            ReplaceRequest(file_path=str(target), old_text="a", new_text="aa", backup=False))

        assert result.success is True
        assert target.read_text(encoding="utf-8") == "aa b aa"
        assert result.data["replacements_made"] == 2

    @pytest.mark.asyncio
    async def test_replace_respects_count(self, tmp_path):
        target = tmp_path / "f.txt"
        target.write_text("x x x", encoding="utf-8")

        result = await self.agent.replace_text(
            ReplaceRequest(file_path=str(target), old_text="x", new_text="y", count=1, backup=False))

        assert target.read_text(encoding="utf-8") == "y x x"
        assert result.data["replacements_made"] == 1

    @pytest.mark.asyncio
    async def test_replace_without_match_leaves_file_and_creates_no_backup(self, tmp_path):
        target = tmp_path / "f.txt"
        target.write_text("abc", encoding="utf-8")

        result = await self.agent.replace_text(ReplaceRequest(file_path=str(target), old_text="zzz", new_text="y"))

        assert result.success is True
        assert result.data["replacements_made"] == 0
        assert not (tmp_path / "f.txt.backup").exists()

    @pytest.mark.asyncio
    async def test_execute_command_handles_non_utf8_output(self, tmp_path):
        result = await self.agent.execute_command(
            TerminalRequest(command="printf 'ok\\377'", working_directory=str(tmp_path)))

        assert result.success is True
        assert result.data["stdout"].startswith("ok")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("timeout", [0, -5, 10 ** 6])
    async def test_execute_command_rejects_out_of_range_timeout(self, tmp_path, timeout):
        result = await self.agent.execute_command(
            TerminalRequest(command="echo hi", working_directory=str(tmp_path), timeout=timeout))

        assert result.success is False
        assert "timeout" in result.error

    @pytest.mark.asyncio
    async def test_execute_command_null_timeout_uses_default(self, tmp_path):
        result = await self.agent.execute_command(
            TerminalRequest(command="echo hi", working_directory=str(tmp_path), timeout=None))

        assert result.success is True

    @pytest.mark.asyncio
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
    async def test_execute_command_timeout_kills_child_processes(self, tmp_path):
        marker = tmp_path / "marker"
        start = time.monotonic()

        result = await self.agent.execute_command(TerminalRequest(
            command=f"(sleep 2 && touch {marker}) & sleep 10",
            working_directory=str(tmp_path), timeout=1))

        assert result.success is False
        assert "timed out" in result.message
        assert time.monotonic() - start < 5
        await asyncio.sleep(2.5)
        assert not marker.exists(), "background child survived the timeout"

    @pytest.mark.asyncio
    async def test_generate_code_includes_existing_code_in_prompt(self):
        self.agent.client = Mock()
        choice = Mock()
        choice.message.content = "code"
        self.agent.client.chat.completions.create = AsyncMock(return_value=Mock(choices=[choice]))

        await self.agent.generate_code(CodeGenerationRequest(
            description="extend", language="python", existing_code="def old():\n    pass"))

        prompt = self.agent.client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        assert "Existing code to extend/modify:\n```python\ndef old():\n    pass\n```" in prompt


class TestWebSocketIntegration:
    """Integration tests for WebSocket functionality"""
    
    @pytest.mark.asyncio
    async def test_websocket_message_handling(self):
        """Test WebSocket message handling"""
        from main import handle_websocket_message, manager
        
        # Mock WebSocket
        mock_websocket = Mock()
        mock_websocket.send_text = AsyncMock()
        
        # Test analyze_code message
        message = json.dumps({
            "action": "analyze_code",
            "data": {
                "code": "def test(): pass",
                "language": "python"
            }
        })
        
        # Mock the agent
        with patch('main.agent') as mock_agent:
            mock_response = Mock()
            mock_response.dict.return_value = {"success": True, "message": "Test"}
            mock_agent.analyze_code = AsyncMock(return_value=mock_response)
            
            await handle_websocket_message(mock_websocket, message)
            
            # Verify WebSocket send was called
            mock_websocket.send_text.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_invalid_json_handling(self):
        """Test handling of invalid JSON messages"""
        from main import handle_websocket_message
        
        mock_websocket = Mock()
        mock_websocket.send_text = AsyncMock()
        
        # Test with invalid JSON
        await handle_websocket_message(mock_websocket, "invalid json")
        
        # Should send error response
        mock_websocket.send_text.assert_called_once()
        call_args = mock_websocket.send_text.call_args[0][0]
        response = json.loads(call_args)
        assert response["success"] is False
        assert "Invalid JSON" in response["message"]
    
    @pytest.mark.asyncio
    async def test_unknown_action_handling(self):
        """Test handling of unknown actions"""
        from main import handle_websocket_message
        
        mock_websocket = Mock()
        mock_websocket.send_text = AsyncMock()
        
        message = json.dumps({
            "action": "unknown_action",
            "data": {}
        })
        
        await handle_websocket_message(mock_websocket, message)
        
        # Should send error response
        mock_websocket.send_text.assert_called_once()
        call_args = mock_websocket.send_text.call_args[0][0]
        response = json.loads(call_args)
        assert response["success"] is False
        assert "Unknown action" in response["message"]

class TestConnectionManager:
    """Test WebSocket connection management"""
    
    def test_connection_management(self):
        """Test connection manager functionality"""
        from main import ConnectionManager
        
        manager = ConnectionManager()
        mock_websocket = Mock()
        
        # Test initial state
        assert len(manager.active_connections) == 0
        
        # Test adding connection
        manager.active_connections.append(mock_websocket)
        assert len(manager.active_connections) == 1
        
        # Test removing connection
        manager.disconnect(mock_websocket)
        assert len(manager.active_connections) == 0

# Test data fixtures
@pytest.fixture
def sample_python_code():
    return """
def fibonacci(n):
    if n <= 1:
        return n
    return fibonacci(n-1) + fibonacci(n-2)

def is_prime(n):
    if n < 2:
        return False
    for i in range(2, int(n**0.5) + 1):
        if n % i == 0:
            return False
    return True
"""

@pytest.fixture
def sample_javascript_code():
    return """
function calculateSum(a, b) {
    return a + b;
}

function findMax(arr) {
    return Math.max(...arr);
}
"""

# Performance tests
class TestPerformance:
    """Performance and load tests"""
    
    @pytest.mark.asyncio
    async def test_concurrent_requests(self):
        """Test handling multiple concurrent requests"""
        agent = DeepAgent()
        agent.client = Mock()
        
        # Mock OpenAI response
        mock_choice = Mock()
        mock_choice.message.content = "Test response"
        mock_response = Mock()
        mock_response.choices = [mock_choice]
        agent.client.chat.completions.create = AsyncMock(return_value=mock_response)
        
        # Create multiple concurrent requests
        requests = [
            CodeAnalysisRequest(code=f"def test{i}(): pass", language="python")
            for i in range(5)
        ]
        
        # Execute concurrently
        tasks = [agent.analyze_code(req) for req in requests]
        results = await asyncio.gather(*tasks)
        
        # All should succeed
        assert all(result.success for result in results)
        assert len(results) == 5

if __name__ == "__main__":
    pytest.main([__file__, "-v"])

class TestApiToken:
    """The optional DEEP_AGENT_API_TOKEN guards the REST API and the WebSocket."""

    def test_without_token_configured_loopback_clients_are_served(self, tmp_path):
        from fastapi.testclient import TestClient
        import main
        with patch.object(main, "API_TOKEN", None):
            client = TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")
            assert client.get("/health").status_code == 200
            ok = client.post("/api/execute", json={"command": "echo hi", "working_directory": str(tmp_path)})
            assert ok.status_code == 200
            assert ok.json()["data"]["stdout"].strip() == "hi"

    def test_without_token_configured_remote_clients_are_rejected(self):
        from fastapi.testclient import TestClient
        import main
        with patch.object(main, "API_TOKEN", None):
            # e.g. a published Docker port or another machine in the LAN
            remote = TestClient(main.app, client=("172.17.0.1", 50000), base_url="http://localhost:8000")
            assert remote.get("/health").status_code == 200
            assert remote.post("/api/execute", json={"command": "echo hi"}).status_code == 403

    def test_without_token_configured_dns_rebinding_host_is_rejected(self):
        from fastapi.testclient import TestClient
        import main
        with patch.object(main, "API_TOKEN", None):
            # loopback peer, but the browser thinks it talks to attacker.example (DNS rebinding)
            client = TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://attacker.example:8000")
            assert client.post("/api/execute", json={"command": "echo hi"}).status_code == 403

    def test_cross_site_origin_is_rejected_for_rest_and_websocket(self, tmp_path):
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect as StarletteDisconnect
        import main
        marker = tmp_path / "pwned"
        with patch.object(main, "API_TOKEN", None):
            client = TestClient(main.app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")
            # fetch(..., {mode: "no-cors", body: new Blob([json])}) sends no Content-Type and no preflight
            body = json.dumps({"command": f"touch {marker}", "working_directory": str(tmp_path)})
            response = client.post("/api/execute", content=body.encode(), headers={"Origin": "https://evil.example"})
            assert response.status_code == 403
            # browsers do not apply CORS to WebSockets at all
            with pytest.raises(StarletteDisconnect):
                with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}) as ws:
                    ws.send_text(json.dumps({"action": "execute_command", "data": json.loads(body)}))
                    ws.receive_text()
            assert not marker.exists()
            # a page served from localhost may still use the API
            local = client.post("/api/list-directory", params={"directory": str(tmp_path)},
                                headers={"Origin": "http://localhost:3000"})
            assert local.status_code == 200

    def test_allowed_origins_can_be_configured(self):
        import main
        with patch.object(main, "ALLOWED_ORIGINS", {"https://app.example.com"}):
            assert main._origin_ok("https://app.example.com/")
            assert main._origin_ok(None)
            assert main._origin_ok("http://127.0.0.1:5173")
            assert main._origin_ok("http://[::1]:5173")
            assert not main._origin_ok("https://evil.example")
            assert not main._origin_ok("null")
            assert not main._origin_ok("https://localhost.evil.example")

    def test_websocket_binary_frame_closes_connection_and_unregisters_it(self):
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect as StarletteDisconnect
        import main
        with patch.object(main, "API_TOKEN", "s3cret"):
            client = TestClient(main.app)
            before = len(main.manager.active_connections)
            with pytest.raises(StarletteDisconnect):
                with client.websocket_connect("/ws?token=s3cret") as ws:
                    ws.send_bytes(b"\x00\x01")
                    ws.receive_text()
            assert len(main.manager.active_connections) == before

    def test_token_is_redacted_from_server_logs(self):
        import logging
        import main
        record = logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1,
                                   '%s - "WebSocket %s" [accepted]', ("127.0.0.1:1", "/ws?token=s3cret&x=1"), None)
        main._RedactTokenFilter().filter(record)
        assert "s3cret" not in record.getMessage()
        assert "token=***" in record.getMessage()

    def test_with_token_configured_requests_need_it(self):
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect as StarletteDisconnect
        import main
        with patch.object(main, "API_TOKEN", "s3cret"):
            client = TestClient(main.app)
            assert client.get("/health").status_code == 200
            assert client.post("/api/execute", json={"command": "echo hi"}).status_code == 401
            assert client.post("/api/execute", json={"command": "echo hi"},
                               headers={"Authorization": "Bearer wrong"}).status_code == 401
            ok = client.post("/api/list-directory", headers={"Authorization": "Bearer s3cret"})
            assert ok.status_code == 200
            with pytest.raises(StarletteDisconnect):
                with client.websocket_connect("/ws") as ws:
                    ws.receive_text()
            with client.websocket_connect("/ws?token=s3cret") as ws:
                ws.send_text("not json")
                assert "Invalid JSON" in ws.receive_text()
