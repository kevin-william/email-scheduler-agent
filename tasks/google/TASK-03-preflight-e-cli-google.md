# TASK-GOOGLE-03 — Preflight, CLI e documentação para provedor Google

- **Status:** Concluída e validada com mocks em `tests/test_preflight.py` e `tests/test_cli_monitor.py`, e `check-llm` real aprovado com `gemini-3-flash-preview`.
- **Pré-requisitos:** [TASK-GOOGLE-01](./TASK-01-fabrica-e-catalogo-google.md) e [TASK-GOOGLE-02](./TASK-02-triagem-e-langgraph-gemini.md)
- **Índice:** [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md)
- **Implementação:** [Passo a passo](./TASK-03-preflight-e-cli-google-passo-a-passo.md)

## Objetivo

Adaptar a verificação de dependências (`src/email_monitor/preflight.py`), os comandos de CLI (`src/email_monitor/cli.py`) e a documentação (`README.md`) para operar com o conector nativo Google (`ChatGoogleGenerativeAI`) quando `llm_provider == "google"`, preservando a política estrita sem modo demo/simulado e o *preflight* obrigatório em `run-once` e `watch`.

## Escopo

- **`src/email_monitor/preflight.py` (`verify_llm_access`, `run_preflight`, `redact_secret`):**
  - Consultar o catálogo nativo `/v1beta/models` via `fetch_llm_models` (autenticado por header `x-goog-api-key`, nunca por *query string*).
  - Confirmar que `GOOGLE_MODEL` está presente no catálogo filtrado para modelos que suportam `generateContent`.
  - Instanciar `ChatGoogleGenerativeAI` via `build_chat_model` (`llm_factory`) e validar *tool calling* real invocando a tool inofensiva `ping` (`PingInput`).
  - Aplicar `redact_secret` com `GOOGLE_API_KEY` (ou a chave do provedor ativo) em qualquer mensagem de erro de catálogo, configuração ou invocação, impedindo vazamento de segredo em exceções e logs.
  - Manter `run_preflight` executando todas as validações obrigatórias (credenciais de runtime, PostgreSQL, FastAPI `/health`, LLM e Gmail IMAP/SMTP) antes de liberar o monitor.
- **`src/email_monitor/cli.py` (`check-llm`, `preflight`, `run-once`, `watch`):**
  - Atualizar textos diagnósticos e de ajuda (`build_parser`, `_run_check_llm`, `_run_preflight`) para refletir o provedor ativo (`Google GenAI` quando `llm_provider == "google"`).
  - Preservar remoção total de `simulate` e `dry_run`, bem como o *preflight* obrigatório e fechamento do `httpx.Client` em `run-once` e `watch`.
- **`README.md`:**
  - Documentar configuração do provedor Google (`LLM_PROVIDER=google`, `GOOGLE_API_KEY`, `GOOGLE_BASE_URL`, `GOOGLE_MODELS_URL`, `GOOGLE_MODEL`), ausência de modo simulado/demo (`ACTION_MODE=draft` ou `auto_send`) e ordem de validação na CLI.

## Comandos

- `appointments-api check-llm` consulta `/v1beta/models` quando `llm_provider == "google"`, confirma a presença de `GOOGLE_MODEL` com suporte a `generateContent`, invoca `ChatGoogleGenerativeAI` com a tool `ping` e valida `AIMessage.tool_calls` sem exigir Gmail ou FastAPI.
- `appointments-api preflight` valida credenciais reais (sem placeholders) e conectividade/autenticação ativa em PostgreSQL, FastAPI `/health`, Google GenAI (catálogo `/v1beta/models` + `GOOGLE_MODEL` + `ping`) e Gmail IMAP/SMTP.
- `appointments-api run-once [--limit N]` executa `preflight` obrigatório e processa um lote no Gmail com `ACTION_MODE` (`draft` ou `auto_send`) usando o limite de `Settings` quando `--limit` é omitido.
- `appointments-api watch [--interval S]` executa `preflight` obrigatório no boot, processa lotes continuamente no intervalo configurado e encerra após o lote em curso ao receber `SIGINT` ou `SIGTERM`.

## Aceite

Atualizar os testes automatizados em `tests/test_preflight.py` e `tests/test_cli_monitor.py` com mocks/fakes (`httpx.MockTransport` e modelo fake compatível com `bind_tools`), cobrindo:

- Consulta ao catálogo `/v1beta/models` (verificando header `x-goog-api-key` e ausência de chave na URL), presença de `GOOGLE_MODEL` com `generateContent` e rejeição de modelo ausente ou sem suporte a `generateContent`.
- Invocação da tool `ping` e falha controlada quando o modelo não retorna a tool call esperada.
- Redação garantida de `GOOGLE_API_KEY` via `redact_secret` em erros de catálogo e de invocação nos testes de `preflight` e `check-llm`.
- Bloqueio de `preflight` com credenciais ausentes ou placeholders, ausência do subcomando `simulate`, *preflight* obrigatório antes de `run-once` e `watch`, respeito a `--limit` e `SIGINT`/`SIGTERM`, e fechamento do `httpx.Client` em sucesso e falha.
- `README.md` atualizado com os parâmetros do conector nativo Google e a sequência de validação real.
