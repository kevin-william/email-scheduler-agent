# TASK-LLM-03 — Pipeline de Processamento (`GmailClient` + LangGraph + `processed_emails`)

- **Status:** Pendente
- **Pré-requisitos:** [TASK-LLM-02](./TASK-02-grafo-langgraph-agendamento.md)
- **Índice da etapa:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Complemento passo a passo literal:** [TASK-03-servico-processamento-email-passo-a-passo.md](./TASK-03-servico-processamento-email-passo-a-passo.md)

---

## 1. Objetivo
Conectar a biblioteca independente [gmail-client](../../libs/gmail-client/README.md) ao grafo LangGraph (`TASK-LLM-02`) e ao registro de deduplicação/auditoria `processed_emails` (via API FastAPI), executando de ponta a ponta leitura, raciocínio, resposta/rascunho e movimentação de pastas conforme `ACTION_MODE`.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/schemas.py`, `src/email_monitor/api/app.py`
- **Criar:** `src/email_monitor/services/processed_emails.py`, `src/email_monitor/api/routes/processed_emails.py` *(endpoints `/processed-emails` para claim atômico `message_id` e atualização de desfecho)*
- **Criar:** `src/email_monitor/monitor.py` *(orquestrador de lote/polling usando `GmailClient` + `httpx.Client` + `build_scheduling_graph`)*
- **Criar:** `tests/test_monitor_pipeline.py`

---

## 3. Fluxo Ponta a Ponta por E-mail
1. **Leitura segura:** `GmailClient.fetch_unread_emails(limit=...)` (via `BODY.PEEK[]`, sem marcar `\Seen` antecipadamente).
2. **Pré-filtro & Claim atômico na API (`POST /processed-emails/claim`):**
   - Tenta registrar `message_id` como `processing`. Se já existir (`409`), pula (idempotência / *never-reply-twice*).
3. **Execução do Grafo LangGraph:**
   - Monta `ToolContext(api_client=..., sender_email=mail.sender_email, ...)` e roda o grafo (`TASK-LLM-02`).
4. **Despacho conforme `ACTION_MODE` e resultado:**
   - **`security_blocked=True`:** não responde nem cria rascunho; garante pasta `Consultas/Quarentena`, move o e-mail (`move_email`) e marca `outcome_status="security_blocked"`.
   - **`not_appointment` (`should_reply=False`):** não responde; em modo não `dry_run`, move para `Consultas/Ignorados` e marca `\Seen` (se `MARK_AS_SEEN=true`).
   - **`dry_run`:** apenas registra `outcome_status="dry_run"` em `PATCH /processed-emails/{id}` e loga o que seria enviado/movido, sem tocar no Gmail.
   - **`draft`:** chama `gmail_client.save_draft_reply(...)`, move para `Consultas/Pendentes` e atualiza `processed_emails` para `drafted`.
   - **`auto_send`:** chama `gmail_client.reply_email(...)`, move para `Consultas/Agendados`, marca `\Seen` e atualiza `processed_emails` para `sent`.

---

## 4. Critérios de Aceite & Testes (`tests/test_monitor_pipeline.py`)
- `test_monitor_deduplicates_already_processed_message_id`
- `test_monitor_dry_run_does_not_draft_send_or_move_gmail`
- `test_monitor_draft_mode_saves_gmail_draft_and_moves_to_pending_folder`
- `test_monitor_auto_send_replies_smtp_and_moves_to_scheduled_folder`
- `test_monitor_quarantines_prompt_injection_without_replying`

### Validação & Rollback
- **Validação:** `.venv/bin/pytest -v tests/test_monitor_pipeline.py`
- **Rollback:** reverter rotas `/processed-emails`, `monitor.py` e `tests/test_monitor_pipeline.py`.
