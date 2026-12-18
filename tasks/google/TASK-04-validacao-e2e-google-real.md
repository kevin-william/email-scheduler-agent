# TASK-GOOGLE-04 — Provisionamento `.venv`/`.env` e validação E2E real com Google GenAI

- **Status:** Concluída e validada ponta a ponta (`.venv` atualizado, suíte completa aprovada com `112 passed` em banco descartável, `.env` ajustado para `LLM_PROVIDER=google`, `GOOGLE_MODEL=gemini-3-flash-preview`, `API_PORT=8001` e `ACTION_MODE=draft`, além de `db-init`, `serve`, `check-llm`, `preflight`, `run-once --limit 5` e `watch` com encerramento por `SIGTERM` aprovados em serviços reais).
- **Pré-requisitos:** [TASK-GOOGLE-00](./TASK-00-config-e-dependencia-google.md) a [TASK-GOOGLE-03](./TASK-03-preflight-e-cli-google.md)
- **Índice:** [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md) · [PLAN_GOOGLE.md](../../PLAN_GOOGLE.md)
- **Implementação:** [Passo a passo](./TASK-04-validacao-e2e-google-real-passo-a-passo.md)

## Objetivo

Provisionar o ambiente virtual (`.venv`) com a nova dependência `langchain-google-genai`, validar toda a suíte automatizada (`pytest`) contra um banco PostgreSQL descartável exclusivo (preservando o banco `email_monitor`), ajustar o `.env` operacional para o provedor nativo Google e executar a validação ponta a ponta (E2E) com serviços reais em `ACTION_MODE=draft`.

## Escopo

1. **Instalação de dependências no `.venv`:**
   - Reinstalar o pacote local `libs/gmail-client` e as dependências principais/desenvolvimento do projeto (`pip install -e ./libs/gmail-client -e ".[dev]"`), garantindo `langchain-google-genai` e `.venv/bin/appointments-api` atualizados.
2. **Suíte `pytest` em banco descartável e higiene de diff:**
   - Executar `libs/gmail-client/tests` e `tests` com `TEST_DATABASE_URL` apontando para um banco PostgreSQL descartável exclusivo (ex.: `email_monitor_test`), pois `tests/conftest.py` executa `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` nas tabelas da aplicação.
   - Executar `git diff --check` para garantir ausência de problemas de formatação ou espaços residuais.
3. **Ajuste do `.env` operacional (sem exposição de segredos):**
   - Definir `LLM_PROVIDER=google` e `GOOGLE_BASE_URL=https://generativelanguage.googleapis.com` (raiz nativa, sem `/v1beta/openai/`).
   - Garantir `GOOGLE_API_KEY` válida e conferir `GOOGLE_MODEL` contra o catálogo real retornado pela API nativa `/v1beta/models` (com suporte a `generateContent`).
   - Verificar ocupação da porta `8000` no host; caso ocupada, configurar porta livre em `API_PORT` e alinhar `API_BASE_URL` (ex.: `8001` e `http://127.0.0.1:8001`).
   - Garantir `GMAIL_ADDRESS` e Senha de App válida em `GMAIL_APP_PASSWORD`, mantendo `ACTION_MODE=draft` (modo seguro sem envio SMTP automático, embora possa criar/alterar registros na agenda e salvar rascunhos no Gmail).
4. **Validação real em ordem obrigatória e atualização de status:**
   - `appointments-api db-init`
   - `appointments-api serve` (com verificação de `/health` na porta configurada)
   - `appointments-api check-llm` (catálogo Google + presença de `GOOGLE_MODEL` + tool call `ping`)
   - `appointments-api preflight` (PostgreSQL + FastAPI `/health` + Google LLM + Gmail IMAP/SMTP)
   - `appointments-api run-once --limit 5` (processamento de lote real em `ACTION_MODE=draft`)
   - `appointments-api watch --interval 30` (validação de ciclo contínuo e encerramento gracioso via `SIGINT` ou `SIGTERM`)
   - Atualizar o status das tarefas em [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md) e nos arquivos de `tasks/google/` ao concluir.

## Aceite

- `.venv` atualizado com `langchain-google-genai` instalado via `pip install -e ./libs/gmail-client -e ".[dev]"`.
- Toda a suíte `pytest` (`libs/gmail-client/tests` e `tests`) aprovada usando `TEST_DATABASE_URL` exclusivo, sem truncar nem alterar o banco operacional `email_monitor`, e `git diff --check` sem erros.
- `.env` configurado com `LLM_PROVIDER=google`, `GOOGLE_BASE_URL=https://generativelanguage.googleapis.com`, `GOOGLE_MODEL` válido no catálogo real, `API_PORT`/`API_BASE_URL` em porta livre, `GMAIL_ADDRESS`/`GMAIL_APP_PASSWORD` válidos e `ACTION_MODE=draft` (sem expor valores de segredos em logs, código ou documentação).
- Comandos `db-init`, `serve`, `check-llm`, `preflight`, `run-once --limit 5` e `watch` (encerrado graciosamente por sinal `SIGINT`/`SIGTERM`) executados com êxito e código de saída `0`.
- Status das tarefas de `TASK-GOOGLE-00` a `TASK-GOOGLE-04` devidamente atualizado após a conclusão da validação real.
