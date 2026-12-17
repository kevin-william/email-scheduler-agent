# TASK-LLM-00 — Fábrica de modelos e configuração do OpenCode Go

- **Status:** Implementação local e alinhamento de endpoints concluídos (`httpx.MockTransport`). Validação remota autenticada pendente (`OPENCODE_API_KEY` ausente no ambiente).
- **Pré-requisito:** [Tools TASK-08](../tools/TASK-08-fabrica-e-suite-integrada.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)

## Objetivo

Reusar `build_chat_model(settings)` para criar um `ChatOpenAI` e `fetch_opencode_models(settings)` para verificar o catálogo. A fábrica recebe configurações e independe de Gmail e PostgreSQL.

## Ajuste pendente

1. Em `config.py` e `.env.example`, manter `OPENCODE_API_KEY` e `OPENCODE_MODEL`. Usar o ID retornado pelo catálogo, sem o prefixo `opencode-go/` usado na interface do OpenCode. `glm-5.3` é um exemplo a confirmar no ambiente.
2. Configurar `OPENCODE_BASE_URL` para a API Go no formato OpenAI Chat Completions. Configurar `OPENCODE_MODELS_URL` com a URL completa do catálogo, `https://opencode.ai/inference/go/v1/models`. A base de inferência vem dos metadados do modelo para Chat Completions, sem o sufixo `/chat/completions`. O código atual usa `/zen/go/v1` para os dois fluxos.
3. Em `agent/llm.py`, manter a validação de credencial, o timeout e a temperatura existentes. A descoberta chama a URL do catálogo com Bearer token e extrai IDs únicos. Falhas devem indicar a operação e o status sem expor a chave. O smoke test autenticado fica na [TASK-LLM-04](./TASK-04-cli-monitor-e-smoke-opencode-go.md).

[OpenCode Go](https://opencode.ai/docs/console/go/#endpoints) · [Formato dos metadados do catálogo](https://opencode.ai/docs/console/api/models/)

## Como as peças se encaixam

- **Chain LCEL:** `prompt | modelo | parser` faz uma chamada para classificar o e-mail. O contrato da triagem está na [TASK-LLM-01](./TASK-01-chain-triagem-email.md).
- **Tools:** `build_scheduling_tools(ctx)` usa o remetente do contexto e a API FastAPI. `bind_tools(tools)` configura os schemas. Após invocar o modelo vinculado, a aplicação lê as chamadas, executa as tools permitidas e devolve cada resultado como `ToolMessage` associado ao ID da chamada.
- **LangGraph:** o grafo da [TASK-LLM-02](./TASK-02-grafo-langgraph-agendamento.md) controla o ciclo entre modelo e tools, o limite de execução e o resultado que o monitor consome.

## Aceite

Casos de credencial ausente, montagem de `ChatOpenAI`, requisição ao catálogo em URL independente e erro HTTP podem ser verificados com `httpx.MockTransport` e credenciais fictícias. Esses casos devem rodar sem a fixture que trunca as tabelas do PostgreSQL. O aceite remoto exige o `check-llm` da TASK-LLM-04.
