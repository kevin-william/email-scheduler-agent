# Exercício 01 — Email Monitor & Agenda (Fase A)

Base implementada conforme o [PLAN.md](./PLAN.md):

1. **Biblioteca independente de Gmail (`libs/gmail-client`)** — cliente IMAP/SMTP puro (sem Web API) capaz de ler e-mails por UID (`BODY.PEEK[]`), responder com threading RFC 5322, salvar rascunhos (`\Draft`), criar pastas e mover e-mails entre pastas.
2. **PostgreSQL em Container (`docker-compose.yml`)** — banco com `btree_gist` e tabelas `clients`, `appointments` (com `ExcludeConstraint` GiST anti-sobreposição), `client_appointments` (N:N) e `processed_emails`.
3. **API FastAPI (`src/email_monitor`)** — CRUD completo para clientes, consultas, disponibilidade e associações cliente↔consulta.

## Como subir e testar

```bash
# 1. Subir o PostgreSQL em container
docker compose up -d

# 2. Criar ambiente virtual e instalar dependências + biblioteca local
python3 -m venv .venv
source .venv/bin/activate
pip install -e ./libs/gmail-client -e ".[dev]"

# 3. Configurar credenciais em .env (já criado a partir de .env.example)
# Edite GMAIL_ADDRESS e GMAIL_APP_PASSWORD no .env

# 4. Executar testes (biblioteca gmail-client + API contra PostgreSQL)
pytest libs/gmail-client/tests tests

# 5. Subir a API FastAPI
appointments-api serve
# Swagger UI: http://127.0.0.1:8000/docs
```
