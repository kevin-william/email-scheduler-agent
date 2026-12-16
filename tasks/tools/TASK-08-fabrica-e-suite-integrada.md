# TASK-08 — Fábrica `build_scheduling_tools`, Validação `bind_tools` e Suíte Integrada

- **Status:** Concluída
- **Pré-requisitos:** [TASK-01](./TASK-01-find-client-by-email.md) até [TASK-07](./TASK-07-cancel-appointment.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Consolidar as 7 tools HTTP-only em `build_scheduling_tools(ctx: ToolContext) -> list[BaseTool]`, garantir que `src/email_monitor/agent/` não tenha nenhum acoplamento direto com banco/SQLAlchemy, validar os schemas via `convert_to_openai_tool` e executar o fluxo completo contra a API FastAPI + PostgreSQL.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/__init__.py`
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Especificação Técnica Detalhada
1. `build_scheduling_tools(ctx: ToolContext) -> list[BaseTool]` montando as 7 tools (`handle_tool_error=True`).
2. Inspeção de schema `convert_to_openai_tool(t)`:
   - Garantir que `api_client`, `sender_email`, `sender_name`, `source_message_id`, `imap_uid`, `mailbox_folder`, `email_subject`, `email_body`, `timezone`, `default_duration_minutes`, `action_mode`, `raw_llm_trace`, `security_incidents` e `email` (em `register_client`) **nunca** apareçam nos parâmetros do LLM.
3. Inspeção arquitetural automatizada: confirmar que nenhum arquivo em `src/email_monitor/agent/` importa `sqlalchemy` ou `email_monitor.db`.
4. Teste ponta a ponta via `TestClient(app)` (`api_client`) conectado ao PostgreSQL containerizado:
   - `find_client_by_email` -> `register_client` -> `list_available_appointment_slots` -> `book_appointment` -> `list_my_appointments` -> `reschedule_appointment` -> `cancel_appointment` -> `list_available_appointment_slots`.
   - Teste de *prompt injection* em `dry_run` validando log JSON + persistência via `POST /security-events`.

---

## 4. Validação Final
```bash
.venv/bin/pytest -v tests/test_agent_tools.py
.venv/bin/pytest -v libs/gmail-client/tests tests
```

### Rollback
Reverter alterações em `src/email_monitor/agent/__init__.py`, `src/email_monitor/agent/tools.py` e `tests/test_agent_tools.py`.
