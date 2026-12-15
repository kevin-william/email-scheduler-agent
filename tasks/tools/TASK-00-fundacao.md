# TASK-00 — Fundação das Tools (`langchain-core`, `ToolContext` e Helpers Compartilhados)

- **Status:** Concluída
- **Pré-requisitos:** Ambiente `.venv` e container `exercicio01_postgres` ativos (Fase A concluída)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Preparar a base técnica comum para todas as tools do agente LangChain:
1. Adicionar as dependências `langchain`, `langchain-core` e `langchain-openai` ao projeto.
2. Criar o helper de busca exata `get_client_by_email` na camada de serviços (`services/clients.py`).
3. Criar o módulo `src/email_monitor/agent/tools.py` com `ToolContext` (contexto oculto do LLM) e os helpers compartilhados de *ownership*, parse temporal, sugestão de horários livres e conversão de exceções de domínio para `ToolException`.

---

## 2. Arquivos Alvo
- **Alterar:** `pyproject.toml`
- **Alterar:** `src/email_monitor/db.py` *(adicionar modelo ORM `SecurityEvent` para tabela `security_events`)*
- **Alterar:** `src/email_monitor/services/clients.py`
- **Criar:** `src/email_monitor/agent/__init__.py`
- **Criar:** `src/email_monitor/agent/security.py` *(exceção `PromptInjectionToolError`, logger estruturado JSON e persistência independente em `security_events`)*
- **Criar:** `src/email_monitor/agent/tools.py` *(estrutura inicial: `ToolContext` e helpers internos)*
- **Criar:** `tests/test_agent_tools.py`

---

## 3. Especificação Técnica Detalhada (Ponta a Ponta)

### 3.1. Dependências (`pyproject.toml`)
Adicionar na lista `dependencies`:
- `"langchain>=0.3.0"`
- `"langchain-core>=0.3.0"`
- `"langchain-openai>=0.2.0"`

Instalar no `.venv`:
```bash
.venv/bin/pip install -e ./libs/gmail-client -e ".[dev]"
```

### 3.2. Helper de Busca Exata (`src/email_monitor/services/clients.py`)
Implementar `get_client_by_email(session: Session, email: str) -> Client | None`:
1. Normalizar o endereço com `normalize_email(email)` (`strip().lower()`).
2. Executar `session.scalar(select(Client).where(Client.email == normalized))`.
3. Retornar o objeto `Client` ou `None` (não lançar `NotFoundError`, pois as tools precisam distinguir consulta/cadastro condicional).

### 3.3. Estrutura `ToolContext` (`src/email_monitor/agent/tools.py`)
Definir `@dataclass(slots=True) class ToolContext`:
- `session: Session` — sessão SQLAlchemy ligada ao PostgreSQL.
- `settings: Settings` — fuso (`timezone`), dias úteis (`work_day_numbers`), horário comercial (`start_time`, `end_time`) e duração padrão (`appointment_duration_minutes`).
- `sender_email: str` — e-mail autenticado do remetente (extraído de `EmailMessageData.sender_email`, normalizado no `__post_init__` via `normalize_email`).
- `sender_name: str = ""` — nome do remetente extraído do header `From`.
- `source_message_id: str = ""` — `Message-ID` do e-mail atual para rastreabilidade em `appointments.source_message_id`.
- `imap_uid: str = ""` — UID IMAP do e-mail original para auditoria forense.
- `mailbox_folder: str = "INBOX"` — pasta IMAP de origem.
- `email_subject: str = ""` — assunto original do e-mail.
- `email_body: str = ""` — corpo integral do e-mail para preservação em incidentes de segurança.
- `action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"`.
- `security_incidents: list[dict[str, Any]] = field(default_factory=list)` — registro em memória dos incidentes detectados na execução atual.
- Propriedade `dry_run -> bool`: retorna `self.action_mode == "dry_run"`.

### 3.4. Auditoria de Segurança e Prompt Injection (`src/email_monitor/db.py` e `src/email_monitor/agent/security.py`)
1. **Tabela `security_events` (`db.py`):**
   - `id` (`SERIAL` PK), `created_at` (`TIMESTAMPTZ`), `event_type` (`VARCHAR(64)` — ex.: `"prompt_injection_attempt"`), `severity` (`VARCHAR(20)` — `"HIGH"` / `"CRITICAL"`), `detection_layer` (`VARCHAR(40)`), `rule_triggered` (`VARCHAR(80)`), `tool_name` (`VARCHAR(80)`), `tool_arguments` (`JSONB`), `attempted_target` (`VARCHAR(255)`), `sender_email` (`VARCHAR(255)`), `sender_name` (`VARCHAR(150)`), `source_message_id` (`VARCHAR(255)`), `imap_uid` (`VARCHAR(64)`), `mailbox_folder` (`VARCHAR(120)`), `email_subject` (`VARCHAR(500)`), `email_body` (`TEXT`), `email_sha256` (`VARCHAR(64)`), `action_mode` (`VARCHAR(20)`), `action_taken` (`VARCHAR(80)`), `raw_llm_trace` (`TEXT`, nullable).
2. **Exceção `PromptInjectionToolError(ToolException)` (`security.py`):**
   - Subclasse explícita de `ToolException` para permitir que tanto testes quanto o orquestrador identifiquem imediatamente um bloqueio por tentativa de *prompt injection* (abortando o loop do agente).
3. **Função `record_prompt_injection(...) -> dict[str, Any]` (`security.py`):**
   - Calcula `email_sha256` (SHA-256 de `subject + "\n" + body`), monta o payload completo com `timestamp_utc` e todos os campos acima.
   - Emite log estruturado JSON no logger dedicado `email_monitor.security` (`logger.warning(...)` / `logger.critical(...)`).
   - Persiste na tabela `security_events` usando **sessão própria vinculada ao `engine`** (`ctx.session.get_bind()`), com `commit()` isolado — garantindo que o log **nunca** se perca por rollback da transação de negócio e seja gravado **inclusive quando `action_mode == "dry_run"`**.
   - Adiciona o payload em `ctx.security_incidents`.

### 3.5. Helpers Compartilhados (`src/email_monitor/agent/tools.py`)
1. **`_require_sender_client(ctx: ToolContext) -> Client`:**
   - Chama `get_client_by_email(ctx.session, ctx.sender_email)`.
   - Se retornar `None`, lança `ToolException("Remetente ainda não possui cadastro. Utilize register_client antes de prosseguir.")`.
2. **`_assert_client_owns_appointment(ctx: ToolContext, appointment_id: int, *, tool_name: str, tool_args: dict[str, Any]) -> tuple[Client, Appointment]`:**
   - Obtém `client = _require_sender_client(ctx)`.
   - Busca `appt = appointment_service.get_appointment(ctx.session, appointment_id)`; se lançar `NotFoundError`, converte em `ToolException(str(exc))`.
   - Verifica se `any(link.client_id == client.id for link in appt.client_links)`.
   - Se **não** pertencer, chama `record_prompt_injection(ctx, rule_triggered="foreign_appointment_access", tool_name=tool_name, tool_arguments=tool_args, attempted_target=f"appointment_id={appointment_id}", severity="HIGH")` e lança `PromptInjectionToolError("Acesso negado: tentativa de acesso a consulta de outro cliente registrada e bloqueada.")`.
   - Retorna `(client, appt)`.
3. **`_parse_iso_datetime(value: str, settings: Settings) -> datetime`:**
   - Executa `datetime.fromisoformat(value.strip())`.
   - Em `ValueError`, lança `ToolException("Formato de data/hora inválido. Use ISO-8601 completo, ex: 2026-12-21T14:00:00-03:00.")`.
   - Se `dt.tzinfo is None`, aplica `dt.replace(tzinfo=settings.tz)`.
   - Caso contrário, converte com `dt.astimezone(settings.tz)`.
4. **`_format_availability_hint(ctx: ToolContext, dt: datetime) -> str`:**
   - Chama `appointment_service.get_availability(ctx.session, ctx.settings, dt.astimezone(ctx.settings.tz).date())`.
   - Se `available_slots` estiver vazio, retorna `"Nenhum horário livre nesta data."`.
   - Caso contrário, formata até os primeiros 8 horários disponíveis como `"HH:MM"` separados por vírgula (ex.: `"09:00, 09:30, 11:00"`).
5. **`_json_result(payload: dict[str, Any]) -> str`:**
   - Serializa com `json.dumps(payload, ensure_ascii=False)` para retorno padronizado ao LLM.

---

## 4. Casos de Borda & Segurança
- `sender_email` passado com espaços ou letras maiúsculas em `ToolContext` deve ser normalizado automaticamente no `__post_init__`.
- Nenhuma função de helper deve expor `session`, `settings` ou `sender_email` como parâmetros de tool visíveis ao LLM.

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_get_client_by_email_normalizes_and_returns_none_when_missing`
- `test_foundation_assert_client_owns_appointment_blocks_and_logs_security_event` *(verifica que além de lançar `PromptInjectionToolError`, grava linha completa em `security_events` mesmo após rollback ou em `dry_run`, e emite log JSON em `email_monitor.security`)*
- `test_foundation_parse_iso_datetime_handles_naive_and_invalid`

### Validação
```bash
.venv/bin/python -c "import langchain_core; from email_monitor.agent.tools import ToolContext; print('ok')"
.venv/bin/pytest -v tests/test_agent_tools.py -k "get_client_by_email or foundation"
```

### Rollback
Reverter alterações em `pyproject.toml` e `src/email_monitor/services/clients.py`; remover `src/email_monitor/agent/` e `tests/test_agent_tools.py`.
