# Exercício 01 — Email Monitor & Agenda

Base implementada conforme o [PLAN.md](./PLAN.md), [TASKS_TOOLS.md](./TASKS_TOOLS.md) e [TASKS_LLM.md](./TASKS_LLM.md):

1. **Biblioteca independente de Gmail (`libs/gmail-client`)** — cliente IMAP/SMTP puro (sem Web API) capaz de ler e-mails por UID (`BODY.PEEK[]`), responder com threading RFC 5322, salvar rascunhos (`\Draft`), criar pastas e mover e-mails entre pastas.
2. **PostgreSQL em Container (`docker-compose.yml`)** — banco com `btree_gist` e tabelas `clients`, `appointments` (com `ExcludeConstraint` GiST anti-sobreposição), `client_appointments` (N:N), `processed_emails` e `security_events`.
3. **API FastAPI (`src/email_monitor`)** — CRUD de clientes, consultas, disponibilidade, associações cliente↔consulta, trilha de auditoria (`/security-events`) e deduplicação (`/processed-emails/claim`, `PATCH /processed-emails/{id}`).
4. **Agente LLM & Monitor (`src/email_monitor/agent`, `monitor.py`, `preflight.py`, `cli.py`)** — triagem LCEL, grafo LangGraph com guardrails de segurança, pipeline de despacho/pastas, preflight obrigatório e CLI (`preflight`, `check-llm`, `run-once`, `watch`).

## Configuração do OpenCode Go e Monitor

Parâmetros principais no `.env` (referência em [`.env.example`](./.env.example)):

- `OPENCODE_API_KEY`: chave de API do OpenCode Go.
- `OPENCODE_BASE_URL`: base OpenAI Chat Completions do OpenCode Go (`https://opencode.ai/inference/go/openai/v1`).
- `OPENCODE_MODELS_URL`: URL do catálogo de modelos (`https://opencode.ai/inference/go/v1/models`).
- `OPENCODE_MODEL`: ID curto retornado pelo catálogo, sem prefixo `opencode-go/` (ex.: `glm-5.3`).
- `ACTION_MODE`: padrão seguro `draft` (opções: `draft`, `auto_send`). Não há modo demo ou simulado em runtime; todas as credenciais reais (`OPENCODE_API_KEY`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` e `DATABASE_URL`) são obrigatórias e validadas antes da execução.
  > **Atenção:** o modo `draft` **altera a agenda** (cria/reagenda com status `pending` ou cancela via API), guardando a resposta como rascunho no Gmail sem envio SMTP automático.
- `MARK_AS_SEEN=false`, `MAX_EMAILS_PER_POLL=10`, `POLL_INTERVAL_SECONDS=30`.

## Como subir e testar

```bash
# 1. Subir o PostgreSQL em container
docker compose up -d

# 2. Criar ambiente virtual e instalar dependências + biblioteca local
python3 -m venv .venv
source .venv/bin/activate
pip install -e ./libs/gmail-client -e ".[dev]"

# 3. Configurar credenciais em .env (a partir de .env.example)

# 4. Executar testes unitários (sem banco) e testes integrados em banco descartável
TEST_DATABASE_URL="postgresql+psycopg://scheduler:scheduler_dev_pass@127.0.0.1:5432/email_monitor_test" \
  .venv/bin/pytest -v libs/gmail-client/tests tests
```

## Ordem de validação com credenciais e acessos reais

1. Configurar credenciais reais no `.env` (a partir de [`.env.example`](./.env.example)), sem placeholders: `OPENCODE_API_KEY`, `OPENCODE_MODEL=glm-5.3`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `DATABASE_URL` e `ACTION_MODE=draft`.
2. Inicializar o banco e subir a API em um terminal:
   ```bash
   appointments-api db-init
   appointments-api serve
   ```
3. Validar catálogo e *tool calling* do OpenCode Go:
   ```bash
   appointments-api check-llm
   ```
4. Executar o *preflight* completo (PostgreSQL, FastAPI `/health`, OpenCode Go e Gmail IMAP/SMTP):
   ```bash
   appointments-api preflight
   ```
5. Processar um lote real em `ACTION_MODE=draft`:
   ```bash
   appointments-api run-once --limit 5
   ```
6. Para execução contínua (executa *preflight* no boot e encerra com segurança em `SIGINT`/`SIGTERM`):
   ```bash
   appointments-api watch --interval 30
   ```
