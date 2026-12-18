# Índice de Tarefas — Conector Nativo Google (`langchain-google-genai`)

> **Status:** Concluída (`TASK-GOOGLE-00` a `TASK-GOOGLE-04` implementadas e validadas em suíte isolada + serviços reais).  
> **Plano completo:** [PLAN_GOOGLE.md](./PLAN_GOOGLE.md)  
> **Pré-requisitos concluídos:** Remoção de modos simulados e `preflight` obrigatório (`9f87065`).

| ID | Escopo | Dependências | Especificação | Passo a passo |
|---|---|---|---|---|
| **TASK-GOOGLE-00** | Dependência `langchain-google-genai`, `LLM_PROVIDER` e normalização `GOOGLE_*` | — | [TASK-00-config-e-dependencia-google.md](./tasks/google/TASK-00-config-e-dependencia-google.md) | [Passo a passo](./tasks/google/TASK-00-config-e-dependencia-google-passo-a-passo.md) |
| **TASK-GOOGLE-01** | Fábrica `ChatGoogleGenerativeAI` e catálogo `/v1beta/models` | TASK-GOOGLE-00 | [TASK-01-fabrica-e-catalogo-google.md](./tasks/google/TASK-01-fabrica-e-catalogo-google.md) | [Passo a passo](./tasks/google/TASK-01-fabrica-e-catalogo-google-passo-a-passo.md) |
| **TASK-GOOGLE-02** | Compatibilidade de triagem LCEL e LangGraph com Gemini | TASK-GOOGLE-01 | [TASK-02-triagem-e-langgraph-gemini.md](./tasks/google/TASK-02-triagem-e-langgraph-gemini.md) | [Passo a passo](./tasks/google/TASK-02-triagem-e-langgraph-gemini-passo-a-passo.md) |
| **TASK-GOOGLE-03** | Preflight, CLI (`check-llm`, `preflight`) e `README.md` | TASK-GOOGLE-01, TASK-GOOGLE-02 | [TASK-03-preflight-e-cli-google.md](./tasks/google/TASK-03-preflight-e-cli-google.md) | [Passo a passo](./tasks/google/TASK-03-preflight-e-cli-google-passo-a-passo.md) |
| **TASK-GOOGLE-04** | Instalação `.venv`, ajuste `.env` e validação E2E real | TASK-GOOGLE-00..03 | [TASK-04-validacao-e2e-google-real.md](./tasks/google/TASK-04-validacao-e2e-google-real.md) | [Passo a passo](./tasks/google/TASK-04-validacao-e2e-google-real-passo-a-passo.md) |
