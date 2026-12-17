# TASK-LLM-04 — CLI e smoke test do OpenCode Go

- **Status:** Implementação e testes com mocks concluídos (`tests/test_cli_monitor.py`). Smoke test autenticado com OpenCode Go e execução em caixa de teste pendentes (`OPENCODE_API_KEY` não configurada e sem ambiente Gmail de teste autorizado).
- **Pré-requisitos:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md) e [TASK-LLM-03](./TASK-03-servico-processamento-email.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Implementação:** [Passo a passo](./TASK-04-cli-monitor-e-smoke-opencode-go-passo-a-passo.md)

## Comandos

- `appointments-api check-llm` consulta o catálogo, invoca o modelo escolhido com uma tool local inofensiva e verifica a chamada retornada. Funciona sem Gmail nem API de agendamento.
- `appointments-api simulate --from <email> --subject <assunto> --body <texto>` executa o grafo em `dry_run` com um e-mail sintético e imprime o desfecho e a resposta proposta. Usa OpenCode Go e a API de agendamento. Pode registrar incidentes de segurança. Não usa IMAP/SMTP, não grava em `processed_emails` e não altera a agenda.
- `appointments-api run-once [--limit 10]` executa um lote no Gmail, com o modo configurado e o limite definido em Settings quando omitido.
- `appointments-api watch [--interval 30]` repete lotes no intervalo configurado e encerra preservando o lote em curso ao receber `SIGINT` ou `SIGTERM`.

## Aceite

Testar os comandos com mocks em `tests/test_cli_monitor.py`, incluindo `check-llm` sem retorno de tool call, `simulate` sem cliente Gmail e fechamento dos clientes HTTP. Documentar no `README.md` o smoke test autenticado com `check-llm` e a simulação com dados sintéticos. Registrar a validação real como pendente enquanto não houver credencial e ambiente de teste autorizados.
