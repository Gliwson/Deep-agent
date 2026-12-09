# Deep Agent Backend - Kompleksowe Narzędzie do Analizy Kodu

Zaawansowane narzędzie do analizy kodu z funkcjami podobnymi do Cursor/Kite, ale w pełni funkcjonalne w Pythonie z obsługą WebSocket i REST API.

## 🚀 Funkcje

### 📁 Operacje na Plikach
- **Odczytywanie plików** - pełna obsługa różnych kodowań
- **Zapisywanie plików** - z automatycznym tworzeniem katalogów i backupów
- **Listowanie katalogów** - szczegółowe informacje o plikach i folderach

### 🔍 Wyszukiwanie i Zamiana
- **Wyszukiwanie tekstu** - z obsługą regex i wyszukiwania case-sensitive
- **Zamiana tekstu** - z kontrolą liczby zamian i backupami
- **Wyszukiwanie w katalogach** - rekurencyjne przeszukiwanie

### 💻 Wykonywanie Komend
- **Terminal** - wykonywanie komend systemowych z timeout
- **Obsługa błędów** - szczegółowe logi i komunikaty

### 🤖 Analiza i Generowanie Kodu
- **Analiza kodu** - jakość, błędy, wydajność, bezpieczeństwo
- **Generowanie kodu** - na podstawie opisu z kontekstem
- **Generowanie testów** - kompletne testy jednostkowe
- **Refaktoryzacja** - optymalizacja i poprawa kodu

### 🧠 Planowanie i Myślenie
- **Planowanie zadań** - szczegółowe plany z zależnościami
- **Analiza ryzyka** - ocena i alternatywne podejścia

### 🎭 Mocki i Symulacje
- **Tworzenie mocków** - API, bazy danych, system plików
- **Symulacje** - testowanie bez rzeczywistych zależności

## 🛠️ Instalacja

```bash
# Klonowanie repozytorium
git clone <repository-url>
cd deep-agent-backend

# Instalacja zależności (requirements-dev.txt dokłada pytest, httpx, flake8)
pip install -r requirements-dev.txt

# Konfiguracja środowiska
cp .env.example .env
# Edytuj .env i dodaj swoje dane Azure OpenAI
```

## 🔧 Konfiguracja Azure OpenAI

### 1. Utwórz zasób Azure OpenAI
1. Przejdź do [Azure Portal](https://portal.azure.com)
2. Utwórz nowy zasób "Azure OpenAI"
3. Wybierz region i warstwę cenową
4. Po utworzeniu, przejdź do "Keys and Endpoint"

### 2. Utwórz deployment modelu
1. W Azure OpenAI Studio, przejdź do "Deployments"
2. Utwórz nowy deployment (np. GPT-4)
3. Zapisz nazwę deploymentu

### 3. Skonfiguruj zmienne środowiskowe
```bash
# Skopiuj plik konfiguracyjny
cp .env.example .env

# Edytuj .env i uzupełnij:
AZURE_OPENAI_API_KEY=your_api_key_here
AZURE_OPENAI_ENDPOINT=https://your-resource-name.openai.azure.com/
AZURE_OPENAI_API_VERSION=2024-02-15-preview
AZURE_OPENAI_DEPLOYMENT_NAME=your-deployment-name
```

## 🚀 Uruchomienie

### Serwer Backend
```bash
python main.py            # domyślnie http://127.0.0.1:8000
```

### Docker
```bash
docker build -t deep-agent .
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env \
  -e DEEP_AGENT_API_TOKEN=$(openssl rand -hex 32) \
  -v "$PWD/workspace:/workspace" deep-agent
```
Obraz działa jako użytkownik bez roota i ma `HEALTHCHECK` na `/health`.

### Testy
Wymagany Python 3.11+ (CI: 3.11, 3.12, 3.13).
```bash
# Testy jednostkowe (bez sieci) + test na żywo Azure OpenAI, pomijany bez kluczy
python -m pytest -v

# Konkretne testy
python -m pytest test_agent.py::TestDeepAgent::test_analyze_code_success -v
```

### Klient WebSocket
```bash
# Tryb automatyczny
python test_websocket_client.py

# Tryb interaktywny
python test_websocket_client.py interactive
```

## 📡 API

### REST Endpoints

#### Analiza Kodu
```http
POST /api/analyze
Content-Type: application/json

{
  "code": "def hello(): return 'world'",
  "language": "python",
  "context": "Simple function"
}
```

#### Generowanie Kodu
```http
POST /api/generate
Content-Type: application/json

{
  "description": "Create a function that calculates factorial",
  "language": "python",
  "context": "Mathematical function"
}
```

#### Operacje na Plikach
```http
POST /api/read-file
Content-Type: application/json

{
  "file_path": "/path/to/file.py",
  "encoding": "utf-8"
}
```

#### Wyszukiwanie
```http
POST /api/search
Content-Type: application/json

{
  "pattern": "function_name",
  "directory": "/path/to/search",
  "case_sensitive": false,
  "regex": false
}
```

#### Wykonywanie Komend
```http
POST /api/execute
Content-Type: application/json

{
  "command": "ls -la",
  "working_directory": "/workspace",
  "timeout": 30
}
```

### WebSocket API

#### Połączenie
```javascript
const ws = new WebSocket('ws://localhost:8000/ws');
```

#### Format Wiadomości
```json
{
  "action": "analyze_code",
  "data": {
    "code": "def hello(): return 'world'",
    "language": "python",
    "context": "Simple function"
  }
}
```

#### Dostępne Akcje
- `analyze_code` - analiza kodu
- `generate_code` - generowanie kodu
- `generate_tests` - generowanie testów
- `refactor_code` - refaktoryzacja
- `read_file` - odczyt pliku
- `write_file` - zapis pliku
- `list_directory` - listowanie katalogu
- `search_text` - wyszukiwanie tekstu
- `replace_text` - zamiana tekstu
- `execute_command` - wykonywanie komend
- `plan_task` - planowanie zadań
- `create_mock` - tworzenie mocków

## 🔧 Konfiguracja

### Zmienne Środowiskowe
```bash
# Azure OpenAI Configuration
AZURE_OPENAI_API_KEY=your_azure_openai_api_key_here
AZURE_OPENAI_ENDPOINT=https://your-resource-name.openai.azure.com/
AZURE_OPENAI_API_VERSION=2024-02-15-preview
AZURE_OPENAI_DEPLOYMENT_NAME=your-deployment-name
```

### Ustawienia Aplikacji
- **Port**: `PORT`, domyślnie 8000
- **Host**: `HOST`, domyślnie `127.0.0.1` (w obrazie Docker `0.0.0.0`)
- **Workspace**: `DEEP_AGENT_WORKSPACE`, domyślnie `/workspace`
- **Limit czasu komend**: `timeout` w `execute_command` (domyślnie 30 s) musi mieścić się w 1…`DEEP_AGENT_MAX_COMMAND_TIMEOUT`
  (domyślnie 600 s); po przekroczeniu zabijana jest cała grupa procesów, nie tylko powłoka
- **Token API**: `DEEP_AGENT_API_TOKEN` — gdy ustawiony, REST wymaga `Authorization: Bearer <token>`,
  a WebSocket `ws://host:8000/ws?token=<token>` (albo tego samego nagłówka). `/` i `/health` są publiczne.
  Token z query stringu jest maskowany (`token=***`) w logach uvicorna.
- **Bez tokenu** serwer obsługuje tylko klientów z loopbacku, którzy adresują go nazwą loopback
  (`localhost`, `127.0.0.1`, `[::1]`). Żądania z sieci, z opublikowanego portu Dockera albo z obcą nazwą hosta
  (DNS rebinding) dostają `403`. W Dockerze token jest więc w praktyce obowiązkowy.
- **Origin**: żądania z nagłówkiem `Origin` (przeglądarka) są przyjmowane tylko z originów loopback
  oraz z listy `DEEP_AGENT_ALLOWED_ORIGINS` (rozdzielanej przecinkami, np. `https://app.example.com`).
  Chroni to przed stronami WWW, które próbowałyby sterować lokalnym agentem: przeglądarki nie stosują CORS
  do WebSocketów, a część żądań POST wysyłają bez preflightu. Klienci spoza przeglądarki (curl, `websockets`)
  nie wysyłają `Origin`, więc ich to nie dotyczy.

## 📊 Przykłady Użycia

### Analiza Kodu
```python
import requests

response = requests.post('http://localhost:8000/api/analyze', json={
    "code": """
def fibonacci(n):
    if n <= 1:
        return n
    return fibonacci(n-1) + fibonacci(n-2)
    """,
    "language": "python",
    "context": "Recursive Fibonacci implementation"
})

print(response.json())
```

### Wyszukiwanie w Kodzie
```python
response = requests.post('http://localhost:8000/api/search', json={
    "pattern": "def.*fibonacci",
    "directory": "/workspace",
    "regex": True
})

print(response.json())
```

### Wykonywanie Komend
```python
response = requests.post('http://localhost:8000/api/execute', json={
    "command": "python --version",
    "timeout": 10
})

print(response.json())
```

## 🧪 Testowanie

### Testy Jednostkowe
```bash
python -m pytest test_agent.py -v
```

`test_azure_openai.py` wykonuje jedno prawdziwe (płatne) wywołanie modelu i uruchamia się tylko, gdy ustawione są
`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT` i `AZURE_OPENAI_DEPLOYMENT_NAME` (także z lokalnego `.env`).
W CI zawsze jest pomijany.

### Testy Integracyjne
```bash
python test_websocket_client.py
```

### Testy Wydajnościowe
```bash
python -m pytest test_agent.py::TestPerformance -v
```

## 🏗️ Architektura

### Komponenty
- **DeepAgent** - główna klasa z logiką biznesową
- **ConnectionManager** - zarządzanie połączeniami WebSocket
- **FastAPI** - framework REST API
- **OpenAI** - integracja z modelem AI

### Struktura Plików
```
├── main.py                 # Główna aplikacja
├── test_agent.py          # Testy jednostkowe
├── test_websocket_client.py # Klient testowy
├── requirements.txt       # Zależności
├── .env.example          # Przykład konfiguracji
└── README.md             # Dokumentacja
```

## 🔒 Bezpieczeństwo

> **Uwaga:** API czyta i zapisuje dowolne pliki dostępne dla procesu oraz wykonuje polecenia powłoki.
> Bez `DEEP_AGENT_API_TOKEN` serwer odmawia klientom spoza loopbacku. Poza localhostem używaj tokenu, TLS
> (reverse proxy) i izolacji (kontener bez roota, zamontowany tylko katalog roboczy). Ścieżki nie są
> ograniczane do workspace, a `execute_command` uruchamia dowolne polecenie powłoki.

- **Walidacja wejścia** - wszystkie dane są walidowane
- **Timeout komend** - ochrona przed zawieszeniem
- **Backup plików** - automatyczne kopie zapasowe
- **Izolacja procesów** - bezpieczne wykonywanie komend

## 🚀 Rozwój

### Dodawanie Nowych Funkcji
1. Dodaj nową metodę do klasy `DeepAgent`
2. Dodaj endpoint REST API
3. Dodaj obsługę WebSocket
4. Napisz testy jednostkowe
5. Zaktualizuj dokumentację

### Wsparcie Języków
Aplikacja obsługuje:
- Python
- JavaScript/TypeScript
- Java
- C#
- Go
- Rust
- PHP
- Ruby

## 📈 Wydajność

- **Asynchroniczność** - obsługa wielu żądań jednocześnie
- **Caching** - optymalizacja powtarzających się operacji
- **Timeout** - kontrola czasu wykonywania
- **Monitoring** - szczegółowe logi

## 🤝 Wsparcie

### Zgłaszanie Problemów
1. Sprawdź logi aplikacji
2. Uruchom testy
3. Sprawdź konfigurację
4. Utwórz issue z szczegółami

### Funkcje na Żądanie
- Dodatkowe języki programowania
- Nowe typy analizy kodu
- Integracje z zewnętrznymi narzędziami
- Rozszerzone API

## 📄 Licencja

MIT License - zobacz plik LICENSE dla szczegółów.

## 🙏 Podziękowania

- Azure OpenAI za usługi AI
- OpenAI za modele GPT-4
- FastAPI za framework webowy
- Pydantic za walidację danych
- Wszystkim kontrybutorom

---

**Deep Agent Backend** - Twój inteligentny asystent do analizy i generowania kodu! 🚀
