# Índice de Tarefas — Integração LLM (OpenCode Go + LangChain + LangGraph)

> **Modo:** Planejamento (sem alteração de código nesta etapa).  
> **Pré-requisitos concluídos:** Fase A (`libs/gmail-client`, PostgreSQL Docker, API FastAPI CRUD) e camada de Tools (`tasks/tools/TASK-00` a `TASK-08`).

| ID | Escopo | Dependências | Arquivo da Tarefa |
|---|---|---|---|
| **TASK-LLM-00** | Guia completo (OpenCode Go, Tools, Chains LCEL, LangGraph) + `config.py` + fábrica `llm.py` | Tools TASK-08 | [TASK-00-guia-e-config-opencode-go.md](./tasks/llm/TASK-00-guia-e-config-opencode-go.md) |
| **TASK-LLM-01** | Chain LCEL de triagem (`triage_chain`) e filtro pré-LLM | TASK-LLM-00 | [TASK-01-chain-triagem-email.md](./tasks/llm/TASK-01-chain-triagem-email.md) |
| **TASK-LLM-02** | Grafo LangGraph de agendamento com `build_scheduling_tools(ctx)` e desvio de segurança | TASK-LLM-00, TASK-LLM-01 | [TASK-02-grafo-langgraph-agendamento.md](./tasks/llm/TASK-02-grafo-langgraph-agendamento.md) |
| **TASK-LLM-03** | Pipeline de processamento (`GmailClient` + LangGraph + `processed_emails` via API + pastas) | TASK-LLM-02 | [TASK-03-servico-processamento-email.md](./tasks/llm/TASK-03-servico-processamento-email.md) |
| **TASK-LLM-04** | CLI (`preflight`, `check-llm`, `run-once`, `watch`) e validação real com OpenCode Go e Gmail | TASK-LLM-03 | [TASK-04-cli-monitor-e-smoke-opencode-go.md](./tasks/llm/TASK-04-cli-monitor-e-smoke-opencode-go.md) |
