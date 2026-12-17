# TASK-LLM-02 — Grafo LangGraph de agendamento

- **Status:** Concluída e validada com modelo roteirizado e transporte HTTP simulado em `tests/test_agent_graph.py`.
- **Pré-requisitos:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md), [TASK-LLM-01](./TASK-01-chain-triagem-email.md) e [Tools TASK-08](../tools/TASK-08-fabrica-e-suite-integrada.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Implementação:** [Passo a passo](./TASK-02-grafo-langgraph-agendamento-passo-a-passo.md)

## Objetivo

Criar `agent/graph.py` para triar o e-mail, conduzir o ciclo entre modelo e tools quando necessário e entregar um `AgentOutcome`. O monitor é responsável por Gmail, pastas e deduplicação.

## Contrato

`AgentOutcome` contém `intent` quando conhecida, `status`, `reply_body` opcional e `appointment_id` somente quando uma operação de agenda foi confirmada pela API. A confirmação vem do retorno de uma tool de escrita. Uma consulta de horários ou um texto final não confirma uma alteração.

| Status | Significado |
| --- | --- |
| `skipped` | E-mail sem assunto de agenda. |
| `reply_only` | Resposta informativa, pedido de esclarecimento ou sugestão após conflito, sem operação de agenda confirmada. |
| `appointment_changed` | Agendamento, reagendamento ou cancelamento confirmado pela API. |
| `simulated` | A tool validou o que faria em `dry_run`. |
| `security_blocked` | A triagem ou uma tool bloqueou o fluxo. |
| `review_required` | Triagem inválida, limite atingido, resultado incerto, resposta vazia ou execução parcial que exige conferência. |

Os modos existentes controlam as tools e o despacho. `dry_run` consulta a API e simula alterações. `draft` aplica alterações reais à agenda e salva a resposta como rascunho. `auto_send` aplica alterações reais e envia a resposta. Se a agenda já tiver sido alterada e a resposta falhar, preserve o ID confirmado no resultado para revisão.

## Aceite

Validar com modelo roteirizado e HTTP simulado em `tests/test_agent_graph.py`. Cobrir triagem sem tools, agenda alterada em `draft`, simulação sem alteração, conflito `409` com sugestão sem confirmação, bloqueios na triagem e na tool, e interrupção após escrita preservando o ID já confirmado.
