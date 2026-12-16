# TASK-00 — Fundação API-First das Tools (`httpx`, Endpoints Auxiliares e `ToolContext`)

- **Status:** Concluída (atualizada para acesso exclusivo via API FastAPI)
- **Pré-requisitos:** Ambiente `.venv` e container `exercicio01_postgres` ativos (Fase A concluída)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Preparar a base técnica comum para todas as tools do agente LangChain **sem acesso direto ao banco de dados** a partir de `src/email_monitor/agent/`:
1. Garantir `httpx>=0.27.0` como dependência principal (não apenas `dev`) junto com `langchain`, `langchain-core` e `langchain-openai`, e adicionar `API_BASE_URL` / `API_TIMEOUT_SECONDS` em `config.py` e `.env.example`.
2. Suportar na API FastAPI os dois recursos necessários para as tools:
   - Filtro exato opcional `email` em `GET /clients` (além do `q`), usando `get_client_by_email`.
   - Endpoint `POST /security-events` para registrar tentativas de *prompt injection* na tabela `security_events`.
3. Refatorar `ToolContext` e helpers para operar exclusivamente via `api_client: httpx.Client` (zero imports de `sqlalchemy` ou `email_monitor.db` dentro de `src/email_monitor/agent/`).

---

## 2. Arquivos Alvo
- **Alterar:** `pyproject.toml`, `.env.example`, `src/email_monitor/config.py`
- **Alterar:** `src/email_monitor/db.py`, `src/email_monitor/schemas.py`, `src/email_monitor/services/clients.py`, `src/email_monitor/api/routes/clients.py`, `src/email_monitor/api/app.py`
- **Criar:** `src/email_monitor/services/security.py`, `src/email_monitor/api/routes/security.py`, `tests/test_security_api.py`
- **Alterar:** `src/email_monitor/agent/__init__.py`, `src/email_monitor/agent/context.py`, `src/email_monitor/agent/security.py`, `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/conftest.py`, `tests/test_clients_api.py`, `tests/test_agent_tools.py`

---

## 3. Especificação Técnica Detalhada (Ponta a Ponta)

### 3.1. Dependências e Config (`pyproject.toml`, `config.py`)
- Mover `"httpx>=0.27.0"` para `dependencies` em `pyproject.toml`.
- Adicionar `api_base_url: str = "http://127.0.0.1:8000"` e `api_timeout_seconds: float = 15.0` em `Settings`.

### 3.2. Endpoints na API FastAPI
1. **`GET /clients` (`api/routes/clients.py`):**
   - Adicionar parâmetro opcional `email: str | None = Query(default=None)`.
   - Quando `email` for informado, chamar `client_service.get_client_by_email(db, email)` e retornar `[client]` ou `[]`.
2. **`POST /security-events` (`services/security.py`, `api/routes/security.py`, `schemas.py`):**
   - `SecurityEventCreate` e `SecurityEventRead`.
   - Gravar na tabela `security_events` (ORM `SecurityEvent` em `db.py`) e retornar HTTP `201 Created`.

### 3.3. `ToolContext` Desacoplado (`src/email_monitor/agent/context.py`)
Definir `@dataclass(slots=True) class ToolContext` **sem** `session: Session`:
- `api_client: httpx.Client` — cliente HTTP apontando para a FastAPI (`TestClient(app)` nos testes; `httpx.Client(base_url=settings.api_base_url)` em produção).
- `sender_email: str` — normalizado via `strip().lower()`.
- `sender_name: str = ""`
- `source_message_id: str = ""`
- `imap_uid: str = ""`
- `mailbox_folder: str = "INBOX"`
- `email_subject: str = ""`
- `email_body: str = ""`
- `timezone: str = "America/Sao_Paulo"`
- `default_duration_minutes: int = 30`
- `action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"`
- `raw_llm_trace: str | None = None`
- `security_incidents: list[dict[str, Any]] = field(default_factory=list)`
- Propriedades: `dry_run -> bool` e `tz -> ZoneInfo`.

### 3.4. Auditoria de Segurança via API (`src/email_monitor/agent/security.py`)
- `PromptInjectionToolError(ToolException)`.
- `record_prompt_injection(...)`:
  1. Calcula `email_sha256` e monta payload forense completo.
  2. Emite log estruturado JSON no logger `email_monitor.security`.
  3. Envia `ctx.api_client.post("/security-events", json=...)` (sempre, inclusive em `dry_run`). Caso ocorra `httpx.HTTPError` ou status `>= 400`, registra o erro no logger de segurança sem suprimir o bloqueio da tool.
  4. Anexa o incidente em `ctx.security_incidents`.

### 3.5. Helpers HTTP Compartilhados (`src/email_monitor/agent/tools.py`)
- `_normalize_email(email: str) -> str`: `email.strip().lower()`.
- `_extract_error_detail(response: httpx.Response) -> str`: extrai `"detail"` do JSON de erro da API com fallback para `response.text`.
- `_api_request(ctx, method, path, **kwargs) -> httpx.Response`: executa `ctx.api_client.request(...)`, convertendo `httpx.HTTPError` em `ToolException("Falha de comunicação com a API de agendamentos: ...")`.
- `_fetch_sender_client(ctx: ToolContext) -> dict[str, Any] | None`: chama `GET /clients` com `params={"email": ctx.sender_email}`.
- `_require_sender_client(ctx: ToolContext) -> dict[str, Any]`: chama `_fetch_sender_client` e lança `ToolException` se `None`.
- `_assert_client_owns_appointment(ctx, appointment_id, *, tool_name, tool_args) -> tuple[dict, dict]`:
  1. Obtém `client = _require_sender_client(ctx)`.
  2. Chama `GET /appointments/{appointment_id}`; se `404`, lança `ToolException`.
  3. Verifica se `any(c["client_id"] == client["id"] for c in appt["clients"])`.
  4. Se não pertencer, chama `record_prompt_injection(..., rule_triggered="foreign_appointment_access")` e lança `PromptInjectionToolError`.
- `_parse_iso_datetime(value: str, tz: ZoneInfo) -> datetime`
- `_format_availability_hint(ctx: ToolContext, dt: datetime) -> str`: chama `GET /appointments/availability?date=YYYY-MM-DD` e formata até 8 horários livres `"HH:MM"`.

---

## 4. Critérios de Aceite & Testes
- Zero imports de `sqlalchemy` ou `email_monitor.db` em `src/email_monitor/agent/*`.
- `GET /clients?email=...` retorna filtro exato normalizado; `POST /security-events` persiste evento `201`.
- `test_foundation_assert_client_owns_appointment_blocks_and_logs_security_event` valida o bloqueio + envio via `POST /security-events` + log JSON.

### Validação
```bash
.venv/bin/pytest -v tests/test_clients_api.py tests/test_security_api.py tests/test_agent_tools.py -k "clients or security or foundation"
```

### Rollback
Reverter alterações em `src/email_monitor/agent/`, rotas adicionadas e testes correspondentes.
