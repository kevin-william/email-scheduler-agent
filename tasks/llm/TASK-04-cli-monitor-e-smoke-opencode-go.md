# TASK-LLM-04 — CLI (`check-llm`, `simulate`, `run-once`, `watch`) e Smoke Test OpenCode Go

- **Status:** Pendente
- **Pré-requisitos:** [TASK-LLM-03](./TASK-LLM-03-servico-processamento-email.md)
- **Índice da etapa:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Complemento passo a passo literal:** [TASK-04-cli-monitor-e-smoke-opencode-go-passo-a-passo.md](./TASK-04-cli-monitor-e-smoke-opencode-go-passo-a-passo.md)

---

## 1. Objetivo
Expor comandos práticos na CLI ([cli.py](../../src/email_monitor/cli.py)) para validar a conexão real com os modelos do **OpenCode Go**, simular e-mails offline sem risco antes de conectar ao Gmail real e rodar o monitor em modo único ou contínuo.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/config.py`, `.env.example`, `src/email_monitor/cli.py`, `README.md`
- **Criar:** `tests/test_cli_monitor.py`

---

## 3. Comandos Planejados na CLI (`appointments-api` / `email-monitor`)
1. **`check-llm`**
   - Chama `fetch_opencode_models(settings)` (`GET https://opencode.ai/zen/go/v1/models`) para listar os modelos ativos na conta.
   - Faz um teste simples `llm.invoke(...)` + `llm.bind_tools(...)` confirmando que o modelo escolhido no `.env` suporta *tool calling*.
2. **`simulate --from <email> --subject <assunto> --body <texto> [--mode dry_run|draft|auto_send]`**
   - Injeta um e-mail sintético (sem conectar no Gmail IMAP/SMTP) contra a API FastAPI rodando (ou `TestClient`) + LLM real do OpenCode Go (padrão `dry_run`), imprimindo o passo a passo de triagem, tool calls executadas e resposta gerada.
3. **`run-once [--limit 10]`**
   - Executa uma varredura única no Gmail via `monitor.py`.
4. **`watch [--interval 30]`**
   - Loop contínuo de monitoramento com tratamento gracioso de `SIGINT`/`SIGTERM`.

---

## 4. Critérios de Aceite & Testes
- Testes automatizados (`tests/test_cli_monitor.py`) cobrindo `check-llm`, `simulate`, `run-once` com mocks de LLM/Gmail.
- Smoke test manual documentado no `README.md` com `OPENCODE_API_KEY` real contra `https://opencode.ai/zen/go/v1`.

### Validação & Rollback
- **Validação:** `.venv/bin/pytest -v tests/test_cli_monitor.py` e `.venv/bin/pytest -v libs/gmail-client/tests tests`
- **Rollback:** reverter alterações em `cli.py`, `config.py`, `.env.example` e `README.md`.
