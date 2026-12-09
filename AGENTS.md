# AGENTS.md

Instrukcje dla agentów kodujących (Claude Code, Codex i inne), którzy zmieniają Deep Agent Backend. Co robi
produkt i jak wygląda API: [README.md](README.md).

Deep Agent to serwer FastAPI w jednym pliku (`main.py`). Przez REST i WebSocket czyta i zapisuje pliki, przeszukuje
katalogi, **wykonuje polecenia powłoki** i woła Azure OpenAI (analiza, generowanie kodu i testów, refaktoryzacja,
planowanie). Każda luka w dostępie do API oznacza zdalne wykonanie kodu, dlatego zasady bezpieczeństwa niżej są
ważniejsze niż wygoda.

## Polecenia

Python 3.12 (jak w CI), wszystko z katalogu głównego repozytorium.

| Polecenie | Co robi |
|---|---|
| `pip install -r requirements-dev.txt` | zależności aplikacji oraz pytest, pytest-asyncio, httpx, flake8 |
| `python -m pytest` | testy jednostkowe; `pytest.ini` wskazuje, które pliki są zbierane |
| `python -m pytest test_agent.py::TestApiToken -v` | jedna klasa albo jeden test (`::Klasa::test_metoda`) |
| `flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics` | twarda bramka CI: błędy składni i niezdefiniowane nazwy |
| `flake8 . --count --exit-zero --max-complexity=10 --max-line-length=127 --statistics` | raport stylu z CI (nie blokuje) |
| `docker build -t deep-agent .` | obraz jak w CI; uruchom, gdy zmieniasz `Dockerfile` albo `requirements.txt` |
| `python main.py` | serwer na `127.0.0.1:8000`; uruchamiaj tylko, gdy zadanie tego wymaga |

Przed oddaniem pracy muszą przejść: twarda bramka flake8 i `python -m pytest`.

## Gdzie co jest

```text
main.py                   cała aplikacja, w kolejności:
                          token API (API_TOKEN, PUBLIC_PATHS, middleware require_token),
                          klient Azure OpenAI (get_azure_openai_client; None bez kluczy),
                          modele żądań Pydantic i AgentResponse,
                          DeepAgent (operacje na plikach, wyszukiwanie, polecenia, wywołania LLM),
                          ConnectionManager i /ws (handle_websocket_message: akcja -> metoda),
                          endpointy REST /api/*, start uvicorn (HOST, PORT)
test_agent.py             testy jednostkowe (pytest-asyncio, mocki, TestClient)
test_azure_openai.py      ręczny test połączenia z prawdziwym Azure OpenAI (płatny)
test_websocket_client.py  ręczny klient WebSocket; wymaga działającego serwera
run_tests.py              wrapper na pytest i klienta WebSocket
.env.example              wszystkie zmienne środowiskowe z opisem
Dockerfile                python:3.12-slim, użytkownik bez roota, HEALTHCHECK na /health
```

## Konwencje

- **Każda operacja `DeepAgent` zwraca `AgentResponse(success, message, data, error)` i nie rzuca wyjątków.** Błąd
  łapiesz w metodzie, logujesz przez `logger.error(...)` i zwracasz `success=False` z komunikatem w `error`.
- **Wywołanie LLM**: najpierw `self._check_client()`, potem `self.client.chat.completions.create(...)` z
  `model=os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4")`. Klienta nie twórz w metodzie, używaj `self.client`.
- **Nowa akcja trafia w cztery miejsca naraz**: metoda w `DeepAgent` (z modelem żądania Pydantic), endpoint
  `@app.post("/api/...")`, gałąź `elif action == "..."` w `handle_websocket_message` i test w `test_agent.py`.
  Dopisz ją też do sekcji API i listy akcji WebSocket w `README.md`.
- **Konfiguracja tylko ze zmiennych środowiskowych.** Nowa zmienna ma bezpieczną wartość domyślną i trafia do
  `.env.example` oraz do sekcji „Zmienne Środowiskowe” w `README.md`.
- **Zależności**: runtime w `requirements.txt`, narzędzia testowe w `requirements-dev.txt`, zawsze z zakresem do
  następnej wersji głównej (`pakiet>=X,<Y`), jak istniejące wpisy.
- Dokumentacja, komentarze w plikach konfiguracyjnych, opisy PR i wiadomości commitów po polsku. Identyfikatory,
  ścieżki REST, akcje WebSocket i pola JSON po angielsku.

## Bezpieczeństwo

- Nie osłabiaj kontroli dostępu. Middleware `require_token` sprawdza każde żądanie HTTP spoza `PUBLIC_PATHS`, więc
  nowy endpoint REST jest chroniony bez dodatkowego kodu: nie dopisuj go do `PUBLIC_PATHS`. Middleware HTTP nie
  obejmuje WebSocketu: `/ws` sprawdza dostęp sam, przed `manager.connect`, i każdy nowy endpoint WebSocket musi
  robić to samo. Tokeny porównuj tylko przez `secrets.compare_digest`.
- Domyślny host zostaje `127.0.0.1`; `0.0.0.0` tylko w obrazie Docker. Obraz działa bez roota.
- Nigdy nie loguj ani nie zwracaj w błędach wartości tokenu, kluczy Azure ani pełnej treści plików.
- **Repozytorium jest publiczne.** Żadnych sekretów, `.env`, prawdziwych endpointów Azure, nazw wewnętrznych hostów,
  firm ani danych osobowych w kodzie, testach, przykładach, commitach i opisach PR. W przykładach używaj
  wartości z `.env.example` (`your-resource-name`, `change-me`).

## Testy

- **Testy nigdy nie wołają prawdziwego modelu.** `main.py` wczytuje `.env` przy imporcie (`load_dotenv()`), więc
  przy prawdziwych kluczach globalny `client` jest prawdziwy. Test podmienia go zawsze, jak w
  `TestDeepAgent.setup_method`: `self.agent.client = Mock()` i
  `client.chat.completions.create = AsyncMock(return_value=...)`.
- Nie uruchamiaj `test_azure_openai.py` (płatne wywołania Azure) ani `test_websocket_client.py` / `run_tests.py`
  (wymagają serwera), chyba że zadanie wprost o to prosi. Gdy w środowisku są ustawione `AZURE_OPENAI_*`, uruchamiaj
  testy jako `python -m pytest test_agent.py`, żeby nie zebrać testu na żywo.
- Operacje na plikach i polecenia testuj w `tmp_path` (albo przez `mock_open` / `patch`), nigdy na `/workspace`
  ani na plikach repozytorium. W testach poleceń używaj nieszkodliwych komend, np. `echo`.
- Testy metod asynchronicznych oznaczaj `@pytest.mark.asyncio`. Token API testuj przez
  `patch.object(main, "API_TOKEN", ...)` i `fastapi.testclient.TestClient`, jak w `TestApiToken`.
- Zmiana kontroli dostępu wymaga testów REST i WebSocket: bez tokenu, ze złym tokenem i z poprawnym.
