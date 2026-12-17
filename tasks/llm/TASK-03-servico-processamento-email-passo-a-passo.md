# Complemento Passo a Passo Literal — `TASK-LLM-03` (Pipeline Gmail + `processed_emails`)

> **Uso deste arquivo:** guia literal, passo a passo, para implementar a [TASK-03-servico-processamento-email.md](./TASK-03-servico-processamento-email.md).  
> **Regra de arquitetura:** o monitor usa `GmailClient` (`libs/gmail-client`) para e-mail e `httpx.Client` para chamar a FastAPI (inclusive `/processed-emails`), mantendo separação limpa entre orquestração e banco PostgreSQL.

---

## Passo 1 — Adicionar schemas de `ProcessedEmail` em `src/email_monitor/schemas.py`
1. Abra `src/email_monitor/schemas.py`.
2. Adicione o tipo `ProcessedOutcomeStatus = Literal["processing", "dry_run", "drafted", "sent", "skipped", "security_blocked", "review_required", "error"]`.
3. Crie a classe `ProcessedEmailClaimCreate(BaseModel)` com os campos:
   - `message_id: str = Field(min_length=1, max_length=255)`
   - `imap_uid: str | None = Field(default=None, max_length=64)`
   - `mailbox_folder: str | None = Field(default=None, max_length=120)`
   - `sender_email: str | None = Field(default=None, max_length=255)`
   - `subject: str | None = Field(default=None, max_length=500)`
4. Crie a classe `ProcessedEmailUpdate(BaseModel)` com os campos opcionais:
   - `intent: str | None = Field(default=None, max_length=50)`
   - `outcome_status: ProcessedOutcomeStatus`
   - `appointment_id: int | None = None`
   - `reply_subject: str | None = Field(default=None, max_length=500)`
   - `reply_body: str | None = None`
   - `error_message: str | None = None`
5. Crie a classe `ProcessedEmailRead(BaseModel)` (`model_config = ConfigDict(from_attributes=True)`) espelhando todas as colunas de `ProcessedEmail` em `src/email_monitor/db.py` (`id`, `message_id`, `imap_uid`, `mailbox_folder`, `sender_email`, `subject`, `intent`, `outcome_status`, `appointment_id`, `reply_subject`, `reply_body`, `error_message`, `processed_at`).

---

## Passo 2 — Criar o serviço `src/email_monitor/services/processed_emails.py`
1. Crie o arquivo `processed_emails.py` dentro de `src/email_monitor/services/`.
2. Implemente a função `claim_processed_email(session: Session, payload: ProcessedEmailClaimCreate) -> ProcessedEmail`:
   - Crie uma instância `ProcessedEmail(..., outcome_status="processing")`.
   - Adicione na `session` e faça `session.commit()`.
   - Se levantar `IntegrityError` (`message_id` já registrado), execute `session.rollback()` e lance `ConflictError(f"Email '{payload.message_id}' already claimed/processed.")`.
   - Caso contrário, `session.refresh(row)` e retorne `row`.
3. Implemente a função `update_processed_email(session: Session, record_id: int, payload: ProcessedEmailUpdate) -> ProcessedEmail`:
   - Busque `session.get(ProcessedEmail, record_id)`. Se `None`, lance `NotFoundError`.
   - Atualize os campos presentes em `payload.model_dump(exclude_unset=True)`, faça `commit()` e `refresh()`, retornando `row`.
4. Implemente a função `list_processed_emails(session: Session, *, outcome_status: str | None = None, limit: int = 50, offset: int = 0) -> list[ProcessedEmail]` ordenada por `id.desc()`.

---

## Passo 3 — Criar as rotas `/processed-emails` em `src/email_monitor/api/routes/processed_emails.py`
1. Crie `processed_emails.py` dentro de `src/email_monitor/api/routes/`.
2. Crie `router = APIRouter(prefix="/processed-emails", tags=["processed-emails"])`.
3. Adicione 3 endpoints:
   - `POST /processed-emails/claim` (`status_code=201`) → chama `claim_processed_email` (retorna `409 Conflict` automaticamente pelo handler global se duplicado).
   - `PATCH /processed-emails/{record_id}` (`status_code=200`) → chama `update_processed_email`.
   - `GET /processed-emails` (`status_code=200`) → chama `list_processed_emails`.
4. Registre `processed_emails_router` em `src/email_monitor/api/app.py` com `app.include_router(processed_emails_router)`.

---

## Passo 4 — Adicionar configurações de pastas/marcação em `src/email_monitor/config.py` e `.env.example`
1. Em `Settings` (`config.py`), adicione:
   - `mark_as_seen: bool = False` (`MARK_AS_SEEN`)
   - `max_emails_per_poll: int = Field(default=10, ge=1, le=100)` (`MAX_EMAILS_PER_POLL`)
   - `poll_interval_seconds: int = Field(default=30, ge=5)` (`POLL_INTERVAL_SECONDS`)
   - `folder_scheduled: str = "Consultas/Agendados"`
   - `folder_pending: str = "Consultas/Pendentes"`
   - `folder_ignored: str = "Consultas/Ignorados"`
   - `folder_quarantine: str = "Consultas/Quarentena"`
2. Adicione as mesmas variáveis comentadas em `.env.example` e `.env`.

---

## Passo 5 — Criar o orquestrador `src/email_monitor/monitor.py`
1. Crie o arquivo `monitor.py` dentro de `src/email_monitor/`.
2. Crie o dataclass/BaseModel `EmailProcessReport` com os campos:
   - `message_id: str`, `uid: str`, `sender_email: str`, `outcome_status: str`, `intent: str = ""`, `appointment_id: int | None = None`, `error: str | None = None`.
3. Crie a classe `EmailMonitorPipeline`:
   - `__init__(self, *, settings: Settings, gmail_client: GmailClient, api_client: httpx.Client, llm: BaseChatModel)`
   - Método `process_single_email(self, mail: EmailMessageData) -> EmailProcessReport`:
     1. **Claim atômico:** chame `POST /processed-emails/claim` com `message_id`, `imap_uid=mail.uid`, `mailbox_folder=mail.mailbox`, `sender_email=mail.sender_email`, `subject=mail.subject`. Se retornar `409`, retorne `EmailProcessReport(..., outcome_status="duplicate_skipped")` sem chamar o LLM.
     2. **Executar LangGraph:** crie `ctx = ToolContext(api_client=self.api_client, sender_email=mail.sender_email, sender_name=mail.sender_name, source_message_id=mail.message_id, imap_uid=mail.uid, mailbox_folder=mail.mailbox, email_subject=mail.subject, email_body=mail.body_text, timezone=self.settings.timezone, default_duration_minutes=self.settings.appointment_duration_minutes, action_mode=self.settings.action_mode)` e chame `outcome = run_scheduling_agent(self.llm, ctx, mail, clinic_name=self.settings.clinic_name, max_iterations=self.settings.llm_max_iterations)`.
     3. **Despacho determinístico por estado:**
        - **Se `outcome.security_blocked`:** nunca responda ao remetente. Se `not ctx.dry_run`, garanta e mova o e-mail para `settings.folder_quarantine` (`self.gmail_client.move_email(mail.uid, ..., create_destination=True)`). Finalize `PATCH /processed-emails/{record_id}` com `outcome_status="security_blocked"`.
        - **Se `not outcome.should_reply`:** caso `not ctx.dry_run`, se `outcome.intent == "not_appointment"`, mova para `settings.folder_ignored` (e marque `\Seen` se `settings.mark_as_seen`). Finalize `PATCH /processed-emails/{record_id}` com `outcome_status="dry_run" if ctx.dry_run else ("review_required" if outcome.intent == "review_required" else "skipped")`.
        - **Se `ctx.dry_run` (`should_reply=True`):** não envie nem salve rascunho no Gmail; atualize `processed_emails` com `outcome_status="dry_run"`, `reply_subject`, `reply_body`, `appointment_id`.
        - **Se `action_mode == "draft"`:** chame `self.gmail_client.save_draft_reply(to_email=mail.sender_email, subject=outcome.reply_subject, body_text=outcome.reply_body, original_message_id=mail.message_id, original_references=mail.references)`, mova para `settings.folder_pending` (`create_destination=True`), marque `\Seen` se `settings.mark_as_seen`, e atualize `processed_emails` para `"drafted"`.
        - **Se `action_mode == "auto_send"`:** chame `self.gmail_client.reply_email(to_email=mail.sender_email, subject=outcome.reply_subject, body_text=outcome.reply_body, original_message_id=mail.message_id, original_references=mail.references, mark_auto_replied=True)`, mova para `settings.folder_scheduled` (`create_destination=True`), marque `\Seen` e atualize `processed_emails` para `"sent"`.
     4. **Tratamento de erro inesperado:** envolva passos 2–3 em `try ... except Exception as exc:` gravando `PATCH /processed-emails/{record_id}` com `outcome_status="error"` e `error_message=str(exc)` (sem marcar `\Seen`, permitindo inspeção ou reprocessamento controlado).
   - Método `run_once(self, *, limit: int | None = None) -> list[EmailProcessReport]`:
     - Chame `emails = self.gmail_client.fetch_unread_emails(mailbox=self.settings.imap_mailbox, limit=limit or self.settings.max_emails_per_poll)`.
     - Processe cada e-mail com `self.process_single_email(mail)` e retorne a lista de relatórios.

---

## Passo 6 — Criar `tests/test_monitor_pipeline.py`
1. Crie um `FakeGmailClient` (ou `MagicMock(spec=GmailClient)`) registrando chamadas a `save_draft_reply`, `reply_email`, `move_email`, `mark_as_seen`.
2. Crie um `FakeChatModel` scriptado para cada cenário.
3. Implemente exatamente estes 5 testes contra o `TestClient(app)` + PostgreSQL containerizado:
   - `test_monitor_deduplicates_already_processed_message_id`
   - `test_monitor_dry_run_does_not_draft_send_or_move_gmail`
   - `test_monitor_draft_mode_saves_gmail_draft_and_moves_to_pending_folder`
   - `test_monitor_auto_send_replies_smtp_and_moves_to_scheduled_folder`
   - `test_monitor_quarantines_prompt_injection_without_replying`

---

## Passo 7 — Validar e commitar atomicamente
1. Execute:
   ```bash
   .venv/bin/pytest -v tests/test_monitor_pipeline.py
   .venv/bin/pytest -v libs/gmail-client/tests tests
   ```
2. Atualize o `- **Status:**` em [TASK-03-servico-processamento-email.md](./TASK-03-servico-processamento-email.md) para `Concluída`.
3. Commit atômico:
   ```bash
   git add .env.example src/email_monitor/config.py src/email_monitor/schemas.py src/email_monitor/services/processed_emails.py src/email_monitor/api/ src/email_monitor/monitor.py tests/test_monitor_pipeline.py tasks/llm/TASK-03-servico-processamento-email.md
   git commit -m "feat(monitor): implement TASK-LLM-03 email monitor pipeline and processed_emails API"
   ```
