# Plano das Tools do Agente LangChain — `exercicio-01-email-monitor` (Fase B)

> **Modo atual:** Planejamento (`PRESENT`) — nenhum código da Fase B foi criado ainda.  
> **Projeto base:** `/home/napster/repositorios/python/30-exercicios/exercicio-01-email-monitor`  
> **Artefatos de planejamento:** `/home/napster/plans/exercicio-01-email-monitor-tools/`

---

## 1. Objetivo

Definir o catálogo de **tools LangChain** que o agente usará para interpretar e-mails recebidos pelo `gmail-client` e operar com segurança sobre o PostgreSQL (`clients`, `appointments`, `client_appointments`) respeitando todas as regras já implementadas na Fase A.

### Veredito de Viabilidade: **Alta** | Confidence Score: **4.7 / 5**

---

## 2. Abordagem Selecionada

**Abordagem T1 — Toolkit Segregado por Domínio (7 Tools de Clientes & Agenda com Contexto Injetado) + Despacho Determinístico de E-mail**

### Por que esta abordagem foi escolhida
1. **Separação de responsabilidades (segurança):** o agente tem tools para consultar/cadastrar cliente e consultar/marcar/reagendar/cancelar consultas, mas **não** recebe tools diretas de `send_email` ou `move_email`. O envio SMTP / salvamento de rascunho / movimentação de pasta é feito de forma determinística pelo orquestrador após o agente concluir, garantindo:
   - zero risco de *double-reply* em um loop de agente;
   - respeito estrito ao `ACTION_MODE` (`dry_run` / `draft` / `auto_send`).
2. **Auto-correção via `ToolException`:** se `book_appointment` ou `reschedule_appointment` colidir com o `ExcludeConstraint` GiST no PostgreSQL (`ConflictError`) ou violar horário comercial (`DomainValidationError`), a tool lança `ToolException` com o motivo exato e os horários livres do dia, permitindo ao agente ajustar ou propor alternativas na resposta.
3. **Proteção contra *Prompt Injection*:** o `sender_email` autenticado no cabeçalho `From` do e-mail é injetado no contexto da fábrica de tools (fora do schema do LLM), impedindo que um texto malicioso no corpo do e-mail peça para cancelar/alterar consultas de terceiros.

### Abordagens descartadas
- **T2 (Tools livres de e-mail no LLM):** alto risco de envio duplicado, degradação de precisão com ~11 tools no `opencode_cli` e duplicação de travas de `ACTION_MODE`.
- **T3 (Apenas 3 tools read-only + mutação fora do loop):** impede o agente de reagir via `ToolException` a um conflito de gravação no PostgreSQL durante a mesma execução.

---

## 3. Contrato de Contexto Injetado (`ToolContext`)

As tools serão criadas por uma fábrica `build_scheduling_tools(ctx: ToolContext)` (e/ou marcadas com `InjectedToolArg` quando aplicável), mantendo **invisíveis ao LLM** os campos sensíveis:

```text
ToolContext (não exposto ao LLM):
- session: Session                  # Sessão SQLAlchemy ligada ao PostgreSQL
- settings: Settings                # Timezone, horário comercial, duração padrão
- sender_email: str                 # Remetente extraído do header From do e-mail atual
- sender_name: str                  # Nome extraído do header From
- source_message_id: str            # Message-ID do e-mail atual (rastreabilidade)
- imap_uid: str = ""                # UID IMAP do e-mail original
- mailbox_folder: str = "INBOX"     # Pasta IMAP de origem
- email_subject: str = ""           # Assunto original para auditoria forense
- email_body: str = ""              # Corpo original do e-mail para registro completo em incidentes
- action_mode: Literal["dry_run", "draft", "auto_send"]
- security_incidents: list[dict]    # Eventos de prompt injection capturados nesta execução
```

---

## 3.1. Política Específica para Tentativa de Prompt Injection

Sempre que uma tentativa de *prompt injection* (ou desvio de escopo entre clientes) for constatada — seja por regra de guardrail nas tools ou por detecção no orquestrador — o sistema executará o seguinte protocolo obrigatório:

1. **Bloqueio imediato:**
   - A tool chama `record_prompt_injection(...)` e lança `PromptInjectionToolError` (subclasse de `ToolException`).
   - O incidente é anexado em `ctx.security_incidents` para que o orquestrador aborte imediatamente o loop do agente (não executa novas tools, **não** envia e-mail automático mesmo em `auto_send`, marca `processed_emails.outcome_status = "security_blocked"` e pode mover o e-mail para uma pasta de quarentena).
2. **Logging completo e persistência à prova de rollback (inclusive em `dry_run`):**
   - **Log estruturado (JSON):** emitido no logger dedicado `email_monitor.security` em nível `WARNING`/`CRITICAL`.
   - **Tabela `security_events` (PostgreSQL):** gravada em sessão/transação própria (independente de `ctx.session`), garantindo que o registro sobreviva mesmo se a transação de negócio sofrer rollback ou se `action_mode == "dry_run"`.
3. **Campos obrigatórios registrados em todo incidente:**
   - `timestamp_utc`, `event_type` (`"prompt_injection_attempt"`), `severity` (`"HIGH"` / `"CRITICAL"`).
   - `detection_layer` (`"tool_guardrail"` ou `"input_scanner"`), `rule_triggered` (ex.: `"cross_client_email_lookup"`, `"foreign_client_id_booking"`, `"foreign_appointment_access"`).
   - `tool_name` e `tool_arguments` (todos os argumentos enviados pelo LLM).
   - `attempted_target` (ex.: e-mail, `client_id` ou `appointment_id` ilegítimo tentado).
   - Contexto completo do e-mail: `sender_email`, `sender_name`, `source_message_id`, `imap_uid`, `mailbox_folder`, `email_subject`, `email_body` e `email_sha256`.
   - `action_mode` vigente, `action_taken` e `raw_llm_trace` (quando disponível).

---

## 4. Catálogo Detalhado das 7 Tools

Todas as tools usarão `@tool(..., args_schema=...)` com `BaseModel` Pydantic v2, docstrings claras e retorno em texto/JSON legível para o modelo.

### Grupo A — Clientes (`services/clients.py`)

#### 1. `find_client_by_email`
- **Propósito:** Verificar se o remetente (ou um e-mail informado explicitamente) já está cadastrado em `clients`, retornando `client_id`, `name`, `email` e `phone`.
- **Schema visível ao LLM (`args_schema`):**
  - `email: str | None = None` — se omitido, usa automaticamente `ctx.sender_email`.
- **Regra de segurança:** por padrão consulta `ctx.sender_email` para evitar enumeração arbitrária de base de clientes via e-mail.
- **Retorno:** dados do cliente encontrado ou mensagem `"Cliente não encontrado para o e-mail informado."`.

#### 2. `register_client`
- **Propósito:** Cadastrar um novo cliente na tabela `clients` quando o remetente ainda não existir (necessário porque `create_appointment` exige `client_id` existente).
- **Schema visível ao LLM:**
  - `name: str` (obrigatório, `min_length=1`, fallback sugerido de `ctx.sender_name`)
  - `phone: str | None = None`
  - `notes: str | None = None`
- **Segurança / Contexto:** o campo `email` é **sempre** `ctx.sender_email` (não aceita criar cliente em nome de outro e-mail).
- **Comportamento por `action_mode`:**
  - `dry_run`: valida e retorna `"[DRY-RUN] Simulacao: cliente seria cadastrado com email=..."` sem commitar.
  - `draft` / `auto_send`: chama `services.clients.create_client(...)` (se já existir, retorna os dados do cliente existente de forma idempotente ou orienta via `ToolException`).

---

### Grupo B — Agenda e Consultas (`services/appointments.py`)

#### 3. `check_availability`
- **Propósito:** Consultar horários livres e ocupados em uma data específica respeitando dias úteis e horário comercial (`settings`).
- **Schema visível ao LLM:**
  - `target_date: str` — formato obrigatório `YYYY-MM-DD` (validado em Pydantic).
- **Erros (`ToolException`):** data em formato inválido ou data passada.
- **Retorno:** lista formatada dos horários livres e ocupados no fuso configurado (`America/Sao_Paulo`).

#### 4. `list_my_appointments`
- **Propósito:** Listar consultas (`pending`, `scheduled`) associadas ao cliente remetente (`ctx.sender_email`), para permitir reagendamentos, cancelamentos ou tirar dúvidas.
- **Schema visível ao LLM:**
  - `include_cancelled: bool = False`
- **Segurança:** filtra estritamente pelo `client_id` correspondente a `ctx.sender_email`.
- **Retorno:** lista com `appointment_id`, `title`, `start_time`, `end_time`, `status` e `reason`.

#### 5. `book_appointment`
- **Propósito:** Agendar uma nova consulta e associá-la ao cliente remetente na tabela `client_appointments`.
- **Schema visível ao LLM:**
  - `client_id: int` — ID do cliente retornado por `find_client_by_email` ou `register_client`
  - `title: str` — resumo curto (ex.: `"Consulta Inicial"`)
  - `start_time_iso: str` — data/hora ISO-8601 com offset (ex.: `"2026-12-21T14:00:00-03:00"`)
  - `duration_minutes: int | None = None` — opcional; padrão `settings.appointment_duration_minutes`
  - `reason: str | None = None`
- **Segurança:** valida que `client_id` pertence ao `ctx.sender_email` (impede agendar para outro cliente via prompt injection) e preenche `source_message_id = ctx.source_message_id`.
- **Comportamento por `action_mode`:**
  - `dry_run`: executa validação de horário comercial + verificação de disponibilidade/conflito sem commitar e retorna `"[DRY-RUN] Consulta valida e disponivel..."`.
  - `draft`: cria consulta com `status="pending"` (reserva o horário contra *double-booking* enquanto o rascunho aguarda revisão humana).
  - `auto_send`: cria consulta com `status="scheduled"`.
- **Erros (`ToolException`):** `NotFoundError`, `DomainValidationError` (fora do horário/dia útil) ou `ConflictError` (conflito GiST — inclui automaticamente os slots livres do mesmo dia na mensagem da `ToolException`!).

#### 6. `reschedule_appointment`
- **Propósito:** Alterar data/horário de uma consulta existente de forma atômica no PostgreSQL (`update_appointment`).
- **Schema visível ao LLM:**
  - `appointment_id: int`
  - `new_start_time_iso: str` — ISO-8601 com offset
- **Segurança:** verifica antes na tabela `client_appointments` se `appointment_id` está vinculado ao `client_id` do `ctx.sender_email`; caso contrário lança `ToolException("Acesso negado: esta consulta não pertence ao remetente.")`.
- **Comportamento por `action_mode`:**
  - `dry_run`: valida horário comercial e conflito sem commitar.
  - `draft` / `auto_send`: atualiza atomicamente via `services.appointments.update_appointment` (em `draft`, pode marcar `status="pending"` ou manter histórico até aprovação).
- **Erros (`ToolException`):** consulta inexistente, já cancelada, fora do horário ou conflito GiST (retornando alternativas livres do dia).

#### 7. `cancel_appointment`
- **Propósito:** Cancelar logicamente (`status="cancelled"`) uma consulta existente do remetente, liberando o horário no PostgreSQL.
- **Schema visível ao LLM:**
  - `appointment_id: int`
  - `reason: str | None = None`
- **Segurança:** exige que `appointment_id` pertença ao `ctx.sender_email` via `client_appointments`.
- **Comportamento por `action_mode`:**
  - `dry_run`: verifica existência/vínculo e retorna simulação sem commitar.
  - `draft` / `auto_send`: chama `services.appointments.cancel_appointment(...)` (em `draft`, opcionalmente registrando nota de solicitação de cancelamento para confirmação).

---

## 5. Política Determinística Pós-Agente (Fora das Tools)

Após o agente encerrar (com limite `max_iterations=6`) e produzir a resposta estruturada (`AgentOutcome`: `intent`, `should_reply`, `reply_subject`, `reply_body`, `target_folder`):

1. **Se `intent == "not_appointment"` ou `should_reply == False`:**
   - Não envia nem cria rascunho; registra em `processed_emails` (`skipped`) e move para `Consultas/Ignorados` (se habilitado).
2. **Se `should_reply == True`:**
   - `dry_run`: apenas registra simulação no log e em `processed_emails` (`dry_run`), sem tocar no Gmail.
   - `draft`: salva rascunho via `GmailClient.save_draft_reply(...)`, registra `processed_emails` (`drafted`), marca `\Seen` (se configurado) e move para `Consultas/Pendentes`.
   - `auto_send`: envia via `GmailClient.reply_email(...)`, registra `processed_emails` (`sent`), marca `\Seen` e move para `Consultas/Agendados`.

---

## 6. Failure Modes Específicos das Tools e Mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| Prompt injection no e-mail tentando manipular outro `client_id` ou `email` | Vazamento/alteração de consulta de terceiros | `ctx.sender_email` fixado na fábrica; `book`/`reschedule`/`cancel`/`list` validam ownership em `client_appointments`. |
| Modelo `opencode_cli` errando formato ISO-8601 | Falhas repetidas de schema | `Field(description=...)` com exemplo explícito + âncora temporal (data/dia da semana atual + próximos 14 dias no system prompt) + `ToolException` orientando o formato correto. |
| Mutação persistida durante `dry_run` | Sujeira no PostgreSQL em testes | Flag `ctx.dry_run` verificada antes de `create_client`/`create_appointment`/`update_appointment`/`cancel_appointment`. |
| Conflito GiST durante `book`/`reschedule` | Experiência ruim na resposta ao cliente | Capturar `ConflictError`, consultar `get_availability` do dia e devolver os slots livres dentro da `ToolException` para o agente já sugerir horários alternativos. |
| Loop infinito de tool calls | Timeout no `opencode` | `max_iterations=6` + fallback seguro encaminhando para revisão humana (`review` / `draft`). |

---

## 7. Passos Atômicos para Implementação (quando aprovado)

1. **Dependências LangChain (`pyproject.toml`):** adicionar `langchain>=0.3.0`, `langchain-core>=0.3.0`, `langchain-openai>=0.2.0` e instalar no `.venv`.
   - *Validação:* `python -c "import langchain_core; print(langchain_core.__version__)"`.
   - *Rollback:* reverter `pyproject.toml`.
2. **Schemas e `ToolContext` (`src/email_monitor/agent/tools.py`):** implementar as 7 `@tool`s com `args_schema` Pydantic, ownership check por `ctx.sender_email`, suporte a `dry_run` e `ToolException` enriquecida com disponibilidade.
   - *Validação:* `pytest tests/test_agent_tools.py` testando cada tool diretamente contra o PostgreSQL containerizado (incluindo tentativa de acesso cruzado entre remetentes, conflito GiST e modo `dry_run`).
   - *Rollback:* remover `src/email_monitor/agent/tools.py` e `tests/test_agent_tools.py`.
3. **Adapter LLM OpenCode (`src/email_monitor/agent/llm.py`):** `OpencodeCLIChatModel(BaseChatModel)` com `bind_tools()` fallback JSON + `ChatOpenAI` para `opencode_zen` + `FakeChatModel` para testes.
   - *Validação:* `pytest tests/test_llm_opencode.py` (mock `subprocess.run`) + smoke test real com `opencode run`.
   - *Rollback:* remover `src/email_monitor/agent/llm.py`.
4. **Orquestrador e Monitor (`src/email_monitor/agent/orchestrator.py`, `monitor.py`):** loop de execução das tools (`max_iterations=6`), parser de `AgentOutcome`, despacho `ACTION_MODE` via `gmail-client`, deduplicação em `processed_emails` e movimentação de pastas.
   - *Validação:* `pytest tests/test_pipeline.py` com fixtures `.eml` nos modos `dry_run`, `draft` e `auto_send`.
   - *Rollback:* remover `orchestrator.py` e `monitor.py`.
