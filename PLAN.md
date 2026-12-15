# Plano de Implementação — `exercicio-01-email-monitor` (MVP)

> **Modo atual:** Planejamento (`PRESENT`) — nenhum código foi criado ainda.  
> **Diretório do projeto:** `/home/napster/repositorios/python/30-exercicios/exercicio-01-email-monitor`  
> **Artefatos de planejamento:** `/home/napster/plans/exercicio-01-email-monitor/`

---

## 1. Objetivo e Escopo Atualizado

Construir um MVP em Python (`3.10+`) com **FastAPI**, **PostgreSQL (container Docker)**, **motor Gmail (IMAP/SMTP)** e orquestração com **LangChain + OpenCode** para monitorar e-mails e gerenciar consultas de clientes.

Para facilitar o desenvolvimento iterativo, o plano divide a entrega em **duas fases claras**:
- **Fase A — Fundação (autorizada para adiantar após aprovação do plano):**
  1. Infraestrutura Docker com **PostgreSQL 17** e configuração via `.env` (incluindo usuário/senha do e-mail e credenciais do banco).
  2. Modelagem relacional com **tabelas para `clients`, `appointments`, `client_appointments` (associação)** e `processed_emails`.
  3. **Motor de e-mail Gmail (IMAP/SMTP):** ler e-mails, responder e-mails (SMTP ou rascunho IMAP `\Draft`), **criar pastas** e **mover e-mails entre pastas**.
  4. **API FastAPI** com **CRUD completo** para clientes, consultas, associação cliente↔consulta e consulta de disponibilidade.
- **Fase B — Inteligência e Orquestração:**
  1. Integração **LangChain + OpenCode** (`opencode_cli` / `opencode_zen`) para interpretar solicitações nos e-mails e acionar a camada de serviços/API.
  2. Loop monitor (`run-once` / `watch`), deduplicação automática, movimentação automática para pastas (ex.: `Consultas/Processados`, `Consultas/Ignorados`) e `ACTION_MODE` (`dry_run` / `draft` / `auto_send`).

---

## 2. Abordagem Selecionada e Evidências

### Veredito de Viabilidade: **Alta** | Confidence Score: **4.5 / 5**

### Abordagem Recomendada: **Pipeline Híbrido LangChain + Camada de Serviços Compartilhada (FastAPI + PostgreSQL GiST)**
- A lógica de negócio (regras de horário, conflito de agenda, CRUD de clientes/consultas/associações e acesso IMAP/SMTP) fica isolada em **serviços Python puros (`services/` + `db/`)**.
- A **API FastAPI** expõe esses serviços via HTTP REST com validação Pydantic v2.
- Na **Fase B**, as chains **LangChain** consomem os mesmos serviços de forma determinística (triagem estruturada JSON → execução segura no PostgreSQL → redação da resposta → movimentação de pasta no Gmail).

*(Alternativas avaliadas e descartadas na validação cruzada: Abordagem 2 — agente LangGraph ReAct autônomo emulando `bind_tools` via CLI; Abordagem 3 — daemon 100% `asyncio` acoplado ao `opencode serve` e `aioimaplib` IDLE. Detalhes completos em `/home/napster/plans/exercicio-01-email-monitor/approaches.json`.)*

---

## 3. Modelagem do Banco de Dados (PostgreSQL em Container)

O container `postgres:17-alpine` será inicializado com `CREATE EXTENSION IF NOT EXISTS btree_gist;`.

### Tabelas Principais

1. **`clients`**
   - `id` (`SERIAL` PK)
   - `name` (`VARCHAR(150)`, NOT NULL)
   - `email` (`VARCHAR(255)`, UNIQUE, NOT NULL, indexado)
   - `phone` (`VARCHAR(40)`, nullable)
   - `notes` (`TEXT`, nullable)
   - `created_at`, `updated_at` (`TIMESTAMPTZ`)

2. **`appointments`**
   - `id` (`SERIAL` PK)
   - `title` (`VARCHAR(200)`, NOT NULL — ex.: *"Consulta Inicial"*)
   - `reason` (`TEXT`, nullable)
   - `start_time` (`TIMESTAMPTZ`, NOT NULL)
   - `end_time` (`TIMESTAMPTZ`, NOT NULL, `CHECK (end_time > start_time)`)
   - `status` (`VARCHAR(20)`, NOT NULL: `pending` | `scheduled` | `cancelled` | `completed`)
   - `source_message_id` (`VARCHAR(255)`, nullable — vínculo com o e-mail que originou a consulta)
   - `notes` (`TEXT`, nullable)
   - `created_at`, `updated_at` (`TIMESTAMPTZ`)
   - **Restrição anti-conflito nativa no PostgreSQL:**
     `ExcludeConstraint((func.tstzrange(start_time, end_time, '[)'), '&&'), where=(status != 'cancelled'), using='gist', name='exclude_active_appointment_overlap')`

3. **`client_appointments`** *(Tabela de Associação N:N)*
   - `id` (`SERIAL` PK)
   - `client_id` (`INTEGER` FK → `clients.id` `ON DELETE CASCADE`, NOT NULL)
   - `appointment_id` (`INTEGER` FK → `appointments.id` `ON DELETE CASCADE`, NOT NULL)
   - `role` (`VARCHAR(30)`, NOT NULL, default `'primary'` — ex.: `primary`, `companion`, `participant`)
   - `created_at` (`TIMESTAMPTZ`)
   - **Restrição:** `UNIQUE (client_id, appointment_id)`

4. **`processed_emails`** *(Auditoria e Deduplicação do Motor de E-mail)*
   - `id` (`SERIAL` PK), `message_id` (`UNIQUE`), `imap_uid`, `mailbox_folder`, `sender_email`, `subject`, `intent`, `outcome_status`, `appointment_id` (FK opcional → `appointments.id`), `reply_subject`, `reply_body`, `error_message`, `processed_at`.

---

## 4. Motor de E-mail Gmail (`gmail_client.py`)

Autenticação via `.env` (`GMAIL_ADDRESS` e `GMAIL_APP_PASSWORD`) usando `imaplib.IMAP4_SSL` (`imap.gmail.com:993`) e `smtplib.SMTP` (`smtp.gmail.com:587` STARTTLS / `465` SSL).

### Capacidades Planejadas
1. **Ler e-mails (`list_emails` / `fetch_unread_emails`):**
   - Seleção de pasta (`INBOX` ou qualquer pasta/label).
   - Busca por **UID** (`UID SEARCH UNSEEN` / `ALL`), leitura sem alterar estado (`UID FETCH (BODY.PEEK[])`), decodificação RFC 2047 e extração limpa de `text/plain` (com fallback HTML).
   - Detecção de mensagens automáticas (`Auto-Submitted`, `Precedence`, `List-Unsubscribe`, `from_self`).
2. **Responder e-mails (`reply_email` / `save_draft_reply`):**
   - Preservação obrigatória da thread RFC 5322 (`Re: ...`, `In-Reply-To`, `References`) e tag `Auto-Submitted: auto-replied`.
   - Suporte tanto ao envio direto via SMTP (`auto_send`) quanto a salvar na pasta de rascunhos descoberta via `IMAP LIST` (`\Drafts` → fallback `[Gmail]/Drafts`) via `APPEND` (`draft`).
3. **Criar pastas (`list_folders` / `create_folder` / `ensure_folder`):**
   - Lista as caixas/labels existentes via `IMAP LIST`.
   - Cria novas pastas/subpastas no Gmail (ex.: `Consultas/Processados`, `Consultas/Ignorados`) de forma idempotente (ignora se já existir).
4. **Mover e-mails entre pastas (`move_email`):**
   - Verifica `CAPABILITY` do servidor: usa `UID MOVE <uid> <dest_folder>` quando suportado (Gmail suporta `MOVE`, RFC 6851) e implementa fallback seguro com `UID COPY` + `UID STORE +FLAGS.SILENT (\Deleted)` + `UID EXPUNGE`.

---

## 5. API FastAPI — CRUD Completo (`api/`)

Aplicação FastAPI rodando com Uvicorn (`http://127.0.0.1:8000` + Swagger em `/docs`):

### Endpoints Planejados
- **Health:** `GET /health` (verifica conexão com PostgreSQL).
- **Clientes (`/clients`) — CRUD completo:**
  - `POST /clients` — cria cliente (`409` se `email` já existir).
  - `GET /clients` — lista com paginação e filtro por nome/email.
  - `GET /clients/{client_id}` — detalha cliente + suas consultas associadas.
  - `PATCH /clients/{client_id}` — atualiza parcialmente (`name`, `email`, `phone`, `notes`).
  - `DELETE /clients/{client_id}` — remove cliente (`204`).
- **Consultas (`/appointments`) — CRUD completo + disponibilidade:**
  - `GET /appointments/availability?date=YYYY-MM-DD` — retorna slots livres e ocupados conforme horário comercial.
  - `POST /appointments` — cria consulta validando horário útil, conflito (`409 Conflict` via `ExclusionViolation`) e opcionalmente já vinculando `client_ids` na tabela `client_appointments`.
  - `GET /appointments` — lista consultas com filtros (`status`, `date_from`, `date_to`, `client_id`).
  - `GET /appointments/{appointment_id}` — detalha consulta + clientes vinculados.
  - `PATCH /appointments/{appointment_id}` — atualiza título, motivo, notas, status ou horário (revalidando conflito no PostgreSQL).
  - `DELETE /appointments/{appointment_id}` — remove ou cancela logicamente (`?hard=true` para exclusão física, padrão cancelamento/exclusão documentada — definiremos `DELETE` para exclusão do registro no CRUD e `POST /appointments/{id}/cancel` para cancelamento preservando histórico).
- **Associação Cliente ↔ Consulta (`/appointments/{appointment_id}/clients` e `/clients/{client_id}/appointments`):**
  - `POST /appointments/{appointment_id}/clients` — vincula um cliente (`client_id`, `role`) à consulta (`409` se já associado).
  - `GET /appointments/{appointment_id}/clients` — lista clientes da consulta.
  - `PATCH /appointments/{appointment_id}/clients/{client_id}` — atualiza `role` da associação.
  - `DELETE /appointments/{appointment_id}/clients/{client_id}` — desvincula cliente da consulta.
  - `GET /clients/{client_id}/appointments` — lista todas as consultas do cliente.
- *(Opcional útil na Fase A)* **Debug/Teste do Motor de E-mail:** comandos CLI locais para testar login IMAP, listar pastas, criar pasta, ler e-mails e mover e-mail sem depender ainda do LLM.

---

## 6. Estrutura de Diretórios Planejada

```text
exercicio-01-email-monitor/
├── PLAN.md
├── docker-compose.yml              # PostgreSQL 17-alpine + healthcheck + volume
├── db/
│   └── init.sql                    # CREATE EXTENSION IF NOT EXISTS btree_gist;
├── pyproject.toml                  # FastAPI, Uvicorn, SQLAlchemy 2, psycopg, LangChain, Pydantic
├── .env.example                    # Modelo com GMAIL_ADDRESS, GMAIL_APP_PASSWORD, DB, OpenCode
├── .env                            # Configuração local (ignorada no git)
├── .gitignore
├── README.md
├── src/
│   └── email_monitor/
│       ├── __init__.py
│       ├── config.py               # Pydantic Settings (.env)
│       ├── db.py                   # Engine, SessionLocal, Base e modelos ORM (clients, appointments, client_appointments, processed_emails)
│       ├── schemas.py              # Schemas Pydantic de entrada/saída (CRUD API + domínio)
│       ├── services/
│       │   ├── clients.py          # CRUD de clientes
│       │   ├── appointments.py     # CRUD de consultas, disponibilidade e associações N:N
│       │   └── gmail_client.py     # IMAP/SMTP: ler, responder/rascunho, criar pastas, mover e-mails
│       ├── api/
│       │   ├── app.py              # Instância FastAPI + lifespan
│       │   └── routes/
│       │       ├── clients.py      # Rotas CRUD /clients
│       │       └── appointments.py # Rotas CRUD /appointments + associações /clients
│       ├── llm/                    # [Fase B] OpenCode CLI/Zen + LangChain chains
│       └── monitor.py              # [Fase B] Pipeline automático de monitoramento
└── tests/
    ├── test_clients_api.py         # CRUD clientes + conflitos
    ├── test_appointments_api.py    # CRUD consultas, associações N:N e ExcludeConstraint
    ├── test_gmail_client.py        # Mock IMAP/SMTP: leitura UID, resposta RFC 5322, criar pasta, mover UID
    └── test_pipeline.py            # [Fase B] Fluxo LangChain offline com .eml
```

---

## 7. Plano de Execução em Passos Atômicos

### Fase A — Infra, Banco, Motor de E-mail e API FastAPI
1. **Scaffold + Docker PostgreSQL + `.env`**
   - *Ação:* Criar `pyproject.toml`, `.gitignore`, `.env.example`, `.env`, `docker-compose.yml` (`postgres:17-alpine`, porta configurável, limite `256M`, `pg_isready`) e `db/init.sql` (`btree_gist`).
   - *Validação:* `docker compose up -d` e `docker compose exec db pg_isready` saudáveis; extensão `btree_gist` ativa.
   - *Rollback:* `docker compose down -v`.
2. **Camada de Banco e Modelos ORM (`config.py`, `db.py`)**
   - *Ação:* Implementar `Settings`, tabelas `clients`, `appointments` (com `ExcludeConstraint` GiST), `client_appointments` e `processed_emails`.
   - *Validação:* Criar tabelas no Postgres e confirmar erro `IntegrityError` ao inserir duas consultas ativas sobrepostas.
   - *Rollback:* `DROP TABLE` / recriação do volume.
3. **Serviços de Clientes, Consultas e Associações (`services/clients.py`, `services/appointments.py`)**
   - *Ação:* Implementar regras de horário comercial, cálculo de slots livres e CRUD completo das 3 entidades + vínculo N:N.
   - *Validação:* Testes unitários/integrados cobrindo CRUD, bordas `[10:00, 10:30)` / `[10:30, 11:00)` e desassociação.
   - *Rollback:* Reverter módulos em `services/`.
4. **API FastAPI (`api/app.py`, `api/routes/*.py`, `schemas.py`)**
   - *Ação:* Expor endpoints REST completos em `/clients`, `/appointments` e `/appointments/{id}/clients` com códigos HTTP corretos (`201`, `204`, `404`, `409`, `422`).
   - *Validação:* `pytest` com `TestClient` (FastAPI) validando todo o CRUD + validação manual via `/docs`.
   - *Rollback:* Reverter módulos em `api/`.
5. **Motor Gmail IMAP/SMTP (`services/gmail_client.py`)**
   - *Ação:* Implementar leitura por UID (`BODY.PEEK[]`), resposta SMTP + rascunho IMAP (`\Draft` com `In-Reply-To`/`References`), criação de pastas (`ensure_folder`) e movimentação (`UID MOVE` com fallback `COPY`+`Deleted`+`EXPUNGE`).
   - *Validação:* `pytest tests/test_gmail_client.py` (IMAP/SMTP simulado + fixtures `.eml`) e comando CLI de smoke check opcional com a conta real.
   - *Rollback:* Reverter `services/gmail_client.py`.

### Fase B — Orquestração LangChain + OpenCode (quando você decidir avançar)
6. **Adapter OpenCode + Chains LangChain (`llm/`)**
   - *Ação:* `OpencodeCLIChatModel` (`opencode run --format json --pure`), opção `opencode_zen` (`ChatOpenAI`), `triage_chain` e `reply_chain`.
   - *Validação:* Testes offline com `FakeLLM` + smoke test com `opencode run`.
7. **Monitor Contínuo e Ações Configuráveis (`monitor.py`)**
   - *Ação:* Loop `run-once` / `watch` integrando `gmail_client` → `processed_emails` → LangChain → `services/appointments` → resposta (`dry_run`/`draft`/`auto_send`) → mover e-mail para pasta de destino.
   - *Validação:* `pytest tests/test_pipeline.py` com `.eml` fixtures nos 3 modos.

---

## 8. Failure Modes Conhecidos e Mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| Pasta `\Drafts` ou hierarquia localizada no Gmail (`[Gmail]/Rascunhos`) | Falha ao salvar rascunho | Detectar pasta com atributo `\Drafts` via `IMAP LIST`. |
| Servidor IMAP sem extensão `MOVE` ou comportamento de labels do Gmail | Falha ao mover e-mail | Checar `CAPABILITY`: usar `UID MOVE` quando disponível e fallback `UID COPY` + `\Deleted` + `EXPUNGE`. |
| Conflito de agenda em requisições simultâneas na API | *Double-booking* | `ExcludeConstraint` GiST no PostgreSQL (`23P01`) capturado e traduzido para HTTP `409 Conflict`. |
| `.env` com credenciais reais commitado por engano | Vazamento de senha | `.gitignore` bloqueando `.env`; apenas `.env.example` versionado. |
| Duplicidade de processamento de e-mail após falha | Resposta duplicada | Claim atômico em `processed_emails` via `message_id` único e `BODY.PEEK[]`. |

---

## 9. Evidências Consultadas
- **GitHub:** [`rajkdas/replydesk-ai`](https://github.com/rajkdas/replydesk-ai) (IMAP UID/`BODY.PEEK[]`, RFC 5322, deduplicação atômica), [`MIRZAREDZIC/inbox-inspector`](https://github.com/MIRZAREDZIC/inbox-inspector), [`GeneralSubhra/doctor-appointment-agent`](https://github.com/GeneralSubhra/doctor-appointment-agent).
- **Documentação / Guias Técnicos:** SQLAlchemy 2.x PostgreSQL `ExcludeConstraint` + `btree_gist` + `tstzrange('[)')`; Python `imaplib` (`LIST`, `CREATE`, `UID MOVE`, `APPEND \Draft`) e `smtplib`; LangChain `BaseChatModel` + `bind_tools`; OpenCode CLI/Zen/Serve.
