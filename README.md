# Exercício 01 — Email Monitor & Agenda

Base implementada conforme o [PLAN.md](./PLAN.md), [TASKS_TOOLS.md](./TASKS_TOOLS.md) e [TASKS_LLM.md](./TASKS_LLM.md):

1. **Biblioteca independente de Gmail (`libs/gmail-client`)** — cliente IMAP/SMTP puro (sem Web API) capaz de ler e-mails por UID (`BODY.PEEK[]`), responder com threading RFC 5322, salvar rascunhos (`\Draft`), criar pastas e mover e-mails entre pastas.
2. **PostgreSQL em Container (`docker-compose.yml`)** — banco com `btree_gist` e tabelas `clients`, `appointments` (com `ExcludeConstraint` GiST anti-sobreposição), `client_appointments` (N:N), `processed_emails` e `security_events`.
3. **API FastAPI (`src/email_monitor`)** — CRUD de clientes, consultas, disponibilidade, associações cliente↔consulta, trilha de auditoria (`/security-events`) e deduplicação (`/processed-emails/claim`, `PATCH /processed-emails/{id}`).
4. **Agente LLM & Monitor (`src/email_monitor/agent`, `monitor.py`, `cli.py`)** — triagem LCEL, grafo LangGraph com guardrails de segurança, pipeline de despacho/pastas e CLI (`check-llm`, `simulate`, `run-once`, `watch`).

## Configuração do OpenCode Go e Monitor

Parâmetros principais no `.env` (referência em [`.env.example`](./.env.example)):

- `OPENCODE_API_KEY`: chave de API do OpenCode Go.
- `OPENCODE_BASE_URL`: base OpenAI Chat Completions do OpenCode Go (`https://opencode.ai/inference/go/openai/v1`).
- `OPENCODE_MODELS_URL`: URL do catálogo de modelos (`https://opencode.ai/inference/go/v1/models`).
- `OPENCODE_MODEL`: ID curto retornado pelo catálogo, sem prefixo `opencode-go/` (ex.: `glm-5.3`).
- `ACTION_MODE`: padrão seguro `dry_run` (opções: `dry_run`, `draft`, `auto_send`).
  > **Atenção:** o modo `draft` **pode alterar a agenda** (cria/reagenda com status `pending` ou cancela via API), mesmo enquanto guarda a resposta apenas como rascunho no Gmail.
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

## Ordem de validação em ambiente de teste autorizado (OpenCode Go)

1. Validar catálogo e *tool calling* sem Gmail nem API de agenda:
   ```bash
   appointments-api check-llm
   ```
2. Subir a API de teste em outro terminal:
   ```bash
   appointments-api serve
   ```
3. Simular um e-mail sintético em `dry_run` (sem IMAP/SMTP, sem gravar em `processed_emails` e sem alterar a agenda):
   ```bash
   appointments-api simulate \
     --from cliente@example.test \
     --subject "Consulta" \
     --body "Quero saber os horários de segunda"
   ```
4. Validar leitura em uma caixa de teste com `ACTION_MODE=dry_run`:
   ```bash
   appointments-api run-once --limit 5
   ```
5. Para execução contínua:
   ```bash
   appointments-api watch --interval 30
   ```
