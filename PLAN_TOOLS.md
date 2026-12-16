# Plano das Tools do Agente LangChain — `exercicio-01-email-monitor` (Fase B)

> **Modo atual:** Planejamento atualizado (API-first)  
> **Projeto base:** `/home/napster/repositorios/python/30-exercicios/exercicio-01-email-monitor`  
> **Artefatos de planejamento:** `/home/napster/plans/exercicio-01-email-monitor-tools/`

---

## 1. Objetivo

Definir o catálogo de **tools LangChain** que o agente usará para interpretar e-mails recebidos pelo `gmail-client` e operar clientes e consultas **exclusivamente através da API FastAPI (HTTP)**, sem acesso direto ao banco de dados PostgreSQL a partir da camada do agente.

### Veredito de Viabilidade: **Alta** | Confidence Score: **4.8 / 5**

---

## 2. Abordagem Selecionada

**Abordagem T1 (API-first) — Toolkit Segregado por Domínio (7 Tools consumindo a FastAPI via `httpx.Client`) + Despacho Determinístico de E-mail**

### Princípios Arquiteturais
1. **Fronteira estrita Agente ↔ API ↔ Banco:** o pacote `src/email_monitor/agent/` **não** importa `sqlalchemy`, `db.py` ou `services/*`. Toda leitura, escrita e auditoria passa por chamadas HTTP (`httpx.Client`) aos endpoints da API FastAPI.
2. **Separação de responsabilidades (segurança):** o agente tem tools para consultar/cadastrar cliente e consultar/marcar/reagendar/cancelar consultas via API, mas **não** recebe tools diretas de `send_email` ou `move_email`. O envio SMTP / salvamento de rascunho / movimentação de pasta é feito de forma determinística pelo orquestrador após o agente concluir.
3. **Auto-correção via `ToolException`:** respostas `409 Conflict` ou `422 Unprocessable Content` da API são convertidas em `ToolException` enriquecida com horários livres consultados em `GET /appointments/availability`.
4. **Proteção contra *Prompt Injection*:** o `sender_email` autenticado no cabeçalho `From` do e-mail é injetado no `ToolContext` (fora do schema do LLM).

---

## 3. Contrato de Contexto Injetado (`ToolContext`)

As tools são criadas por fábricas ligadas ao `ToolContext` (mantendo **invisíveis ao LLM** todos os campos de infraestrutura e contexto do e-mail):

```text
ToolContext (não exposto ao LLM):
- api_client: httpx.Client          # Cliente HTTP configurado com API_BASE_URL (ou TestClient nos testes)
- sender_email: str                 # Remetente extraído do header From do e-mail atual
- sender_name: str = ""             # Nome extraído do header From
- source_message_id: str = ""       # Message-ID do e-mail atual
- imap_uid: str = ""                # UID IMAP do e-mail original
- mailbox_folder: str = "INBOX"     # Pasta IMAP de origem
- email_subject: str = ""           # Assunto original para auditoria forense
- email_body: str = ""              # Corpo integral do e-mail
- timezone: str = "America/Sao_Paulo"
- default_duration_minutes: int = 30
- action_mode: Literal["dry_run", "draft", "auto_send"] = "draft"
- raw_llm_trace: str | None = None
- security_incidents: list[dict]    # Eventos de prompt injection capturados nesta execução
```

---

## 3.1. Política Específica para Tentativa de Prompt Injection

Sempre que uma tentativa de *prompt injection* (ou acesso cruzado entre clientes) for constatada:

1. **Bloqueio imediato:**
   - A tool chama `record_prompt_injection(...)` e lança `PromptInjectionToolError` (subclasse de `ToolException`).
   - O incidente é anexado em `ctx.security_incidents` para que o orquestrador aborte o loop do agente, bloqueie qualquer envio automático (`auto_send`), registre `security_blocked` em `processed_emails` e possa mover a mensagem para quarentena.
2. **Logging completo + Persistência via API (inclusive em `dry_run`):**
   - **Log estruturado (JSON):** emitido no logger dedicado `email_monitor.security` (`WARNING`/`CRITICAL`).
   - **Endpoint `POST /security-events` na API FastAPI:** persiste na tabela `security_events` do PostgreSQL em transação própria da requisição HTTP, inclusive quando `action_mode == "dry_run"`. Caso a API esteja temporariamente indisponível, o erro é logado localmente sem impedir o bloqueio da tool.
3. **Campos obrigatórios registrados:**
   - `timestamp_utc`, `event_type` (`"prompt_injection_attempt"`), `severity` (`"HIGH"` / `"CRITICAL"`).
   - `detection_layer`, `rule_triggered`, `tool_name`, `tool_arguments`, `attempted_target`.
   - Contexto completo do e-mail: `sender_email`, `sender_name`, `source_message_id`, `imap_uid`, `mailbox_folder`, `email_subject`, `email_body`, `email_sha256`.
   - `action_mode`, `action_taken`, `raw_llm_trace`.

---

## 4. Mapeamento das 7 Tools → Endpoints FastAPI

| Tool | Endpoint FastAPI | Regra / Segurança |
|---|---|---|
| `find_client_by_email` | `GET /clients?email=...` | Bloqueia com `PromptInjectionToolError` se `email != ctx.sender_email` |
| `register_client` | `POST /clients` (fallback `GET /clients?email=...` em `409`) | Fixa `email = ctx.sender_email`; em `dry_run` não chama `POST` |
| `list_available_appointment_slots` | `GET /appointments/availability?date=YYYY-MM-DD` | Rejeita datas passadas ou formato inválido |
| `list_my_appointments` | `GET /appointments?client_id=...` | Resolve `client_id` via `ctx.sender_email` |
| `book_appointment` | `POST /appointments` | Valida ownership do `client_id`; em `dry_run` valida via `/availability` sem `POST`; traduz `409` em `ToolException` com slots livres |
| `reschedule_appointment` | `GET /appointments/{id}` + `PATCH /appointments/{id}` | Verifica ownership antes; preserva horário antigo em `409`; em `dry_run` valida sem `PATCH` |
| `cancel_appointment` | `GET /appointments/{id}` + `DELETE /appointments/{id}` (+ `PATCH` p/ `notes`) | Verifica ownership antes; idempotente se já cancelada; em `dry_run` simula sem `DELETE` |
| *(Auditoria)* | `POST /security-events` | Sempre executado (mesmo em `dry_run`) quando há *prompt injection* |

---

## 5. Política Determinística Pós-Agente (Fora das Tools)

Após o agente encerrar (`max_iterations=6`) e retornar `AgentOutcome`:
1. Se `ctx.security_incidents` não estiver vazio: aborta resposta automática, registra `security_blocked` e move para quarentena.
2. Se `intent == "not_appointment"` ou `should_reply == False`: registra `skipped` e move para pasta configurada.
3. Caso contrário aplica `ACTION_MODE` via `GmailClient`:
   - `dry_run`: registra simulação sem tocar no Gmail.
   - `draft`: salva rascunho (`save_draft_reply`) e move para `Consultas/Pendentes`.
   - `auto_send`: envia resposta (`reply_email`) e move para `Consultas/Agendados`.
