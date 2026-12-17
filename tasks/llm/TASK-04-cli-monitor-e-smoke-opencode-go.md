# TASK-LLM-04 — CLI e smoke test do OpenCode Go

- **Status:** Implementação e testes com mocks concluídos (`tests/test_cli_monitor.py`). Smoke test autenticado com OpenCode Go e execução em caixa de teste pendentes (`OPENCODE_API_KEY` não configurada e sem ambiente Gmail de teste autorizado).
- **Pré-requisitos:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md) e [TASK-LLM-03](./TASK-03-servico-processamento-email.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Implementação:** [Passo a passo](./TASK-04-cli-monitor-e-smoke-opencode-go-passo-a-passo.md)

## Comandos

- `appointments-api preflight` valida credenciais reais (sem placeholders) e conectividade/autenticação ativa em PostgreSQL, FastAPI `/health`, OpenCode Go (catálogo + modelo + `ping`) e Gmail IMAP/SMTP.
- `appointments-api check-llm` consulta o catálogo, confirma a presença do `OPENCODE_MODEL` configurado, invoca o modelo com uma tool local inofensiva (`ping`) e verifica a chamada retornada. Funciona sem Gmail nem API de agendamento.
- `appointments-api run-once [--limit 10]` executa `preflight` obrigatório e processa um lote no Gmail com o modo configurado (`draft` ou `auto_send`) e o limite definido em Settings quando omitido.
- `appointments-api watch [--interval 30]` executa `preflight` no boot, repete lotes no intervalo configurado e encerra preservando o lote em curso ao receber `SIGINT` ou `SIGTERM`.

## Aceite

Testar os comandos com mocks em `tests/test_cli_monitor.py` e `tests/test_preflight.py`, incluindo `check-llm` sem retorno de tool call ou modelo fora do catálogo, remoção de `simulate`, bloqueio de `preflight` sem chaves/placeholders e fechamento dos clientes HTTP. Documentar no `README.md` a validação com credenciais e acessos reais (`preflight`, `check-llm`, `run-once`, `watch`). Registrar a validação real como pendente enquanto as chaves reais no `.env` não forem fornecidas.
