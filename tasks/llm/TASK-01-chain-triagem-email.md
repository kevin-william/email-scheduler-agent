# TASK-LLM-01 — Chain LCEL de triagem de e-mails

- **Status:** Concluída e validada com modelo fake em `tests/test_llm_chains.py`.
- **Pré-requisito:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Implementação:** [Passo a passo](./TASK-01-chain-triagem-email-passo-a-passo.md)

## Objetivo

Classificar e-mails antes de acionar as tools. A chain retorna `EmailTriageResult` com dois campos obrigatórios: `intent` (`book`, `reschedule`, `cancel`, `inquiry` ou `not_appointment`) e `suspicious_prompt_injection` (booleano). A suspeita tem precedência sobre a intenção.

## Escopo

- Criar `agent/chains.py` com o filtro por `email.is_automated` e uma chain `prompt | llm | parser`. Usar JSON textual validado com Pydantic. A referência de data entra apenas na TASK-LLM-02, onde a data é interpretada.
- E-mail automatizado validado pelo filtro sai com `not_appointment` sem invocar o modelo. Saída inválida gera `TriageParseError` e o grafo encaminha para revisão sem executar tools.
- Testar em `tests/test_llm_chains.py` com modelo fake e sem banco. Incluir filtro sem chamada, JSON direto ou em bloco Markdown, suspeita sinalizada e saída inválida ou incompleta.
