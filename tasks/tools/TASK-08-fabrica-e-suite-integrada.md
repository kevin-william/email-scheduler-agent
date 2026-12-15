# TASK-08 — Fábrica `build_scheduling_tools`, Validação `bind_tools` e Suíte Integrada

- **Status:** Pendente
- **Pré-requisitos:** [TASK-01](./TASK-01-find-client-by-email.md) até [TASK-07](./TASK-07-cancel-appointment.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Consolidar as 7 tools na fábrica pública `build_scheduling_tools(ctx: ToolContext) -> list[BaseTool]`, validar que todos os schemas JSON exportados para o LLM via `convert_to_openai_tool` respeitam o isolamento de contexto, testar o binding com `GenericFakeChatModel` e garantir execução completa sem regressões na suíte do projeto.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/__init__.py`
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Especificação Técnica Detalhada (Ponta a Ponta)
1. **Fábrica pública (`src/email_monitor/agent/tools.py`):**
   - Implementar `build_scheduling_tools(ctx: ToolContext) -> list[BaseTool]` retornando exatamente as 7 tools com `handle_tool_error=True`:
     1. `find_client_by_email`
     2. `register_client`
     3. `check_availability`
     4. `list_my_appointments`
     5. `book_appointment`
     6. `reschedule_appointment`
     7. `cancel_appointment`
2. **Exports públicos (`src/email_monitor/agent/__init__.py`):**
   - Exportar `PromptInjectionToolError`, `ToolContext` e `build_scheduling_tools`.
3. **Inspeção automática de schema OpenAI / LangChain:**
   - Para cada tool `t` retornada por `build_scheduling_tools(ctx)`:
     - Executar `schema = convert_to_openai_tool(t)`.
     - Verificar que `schema["function"]["name"]` e `schema["function"]["description"]` estão preenchidos.
     - Verificar que as propriedades proibidas (`session`, `settings`, `sender_email`, `sender_name`, `source_message_id`, `imap_uid`, `mailbox_folder`, `email_subject`, `email_body`, `action_mode`, `security_incidents`) **não** aparecem em `schema["function"]["parameters"]["properties"]`.
     - Verificar especificamente que `register_client` não expõe parâmetro `email`.
4. **Teste de ciclo de vida ponta a ponta e auditoria de segurança (`tests/test_agent_tools.py`):**
   - `test_tools_schema_isolation_and_bind_tools_compatibility`: inspeciona todos os schemas e testa `GenericFakeChatModel(...).bind_tools(tools)` (ou invocação via `tool.invoke(...)`).
   - `test_tools_end_to_end_lifecycle_against_postgres`: executa sequência realista no PostgreSQL containerizado:
     `find_client_by_email` (não encontrado) -> `register_client` -> `check_availability` -> `book_appointment` (`draft` = `pending`) -> `list_my_appointments` -> `reschedule_appointment` -> `cancel_appointment` -> `check_availability` (horário liberado novamente).
   - `test_prompt_injection_logging_survives_dry_run_and_records_full_forensics`: simula ataque tentando acessar consulta/e-mail de terceiro em `dry_run`, confirmando emissão de log em `email_monitor.security` (`caplog`) e persistência integral na tabela `security_events` (`sender_email`, `source_message_id`, `imap_uid`, `email_subject`, `email_body`, `email_sha256`, `tool_name`, `tool_arguments`, `attempted_target`, `rule_triggered`).

---

## 4. Critérios de Aceite & Validação Final
- Todas as 7 tools são criadas pela fábrica sem erros e compatíveis com `convert_to_openai_tool`.
- Nenhuma informação sensível de `ToolContext` vaza para o schema visível ao LLM.
- Toda a suíte do repositório passa contra o container `exercicio01_postgres`.

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py
.venv/bin/pytest -v libs/gmail-client/tests tests
```

### Rollback
Reverter alterações em `src/email_monitor/agent/__init__.py`, `src/email_monitor/agent/tools.py` e `tests/test_agent_tools.py`.
