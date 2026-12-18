# TASK-GOOGLE-02 — Compatibilidade de triagem LCEL e LangGraph com Gemini

- **Status:** Concluída e validada em `tests/test_llm_chains.py`, `tests/test_agent_graph.py` e `tests/test_agent_tools.py` (`bind_tools` com `ChatGoogleGenerativeAI`).
- **Pré-requisitos:** [TASK-GOOGLE-01](./TASK-01-fabrica-e-catalogo-google.md)
- **Índice:** [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md)
- **Implementação:** [Passo a passo](./TASK-02-triagem-e-langgraph-gemini-passo-a-passo.md)

## Objetivo

Garantir compatibilidade integral de `src/email_monitor/agent/chains.py`, `src/email_monitor/agent/graph.py` e `src/email_monitor/agent/tools.py` com o conector nativo `ChatGoogleGenerativeAI` (`langchain-google-genai`), assegurando triagem estruturada, *tool calling* multi-turn com preservação de metadados Gemini e cobertura explícita na suíte de testes sem violar a fronteira de acesso exclusivo via HTTP.

## Escopo

- **`src/email_monitor/agent/chains.py`:**
  - Normalizar respostas em blocos estruturados (`AIMessage.content` como `list[dict | str]`, além de `str`) antes do parser estrito `_parse_triage_output` para `EmailTriageResult`, substituindo a dependência rígida de `StrOutputParser()` por extração resiliente de texto.
  - Preservar integralmente o pré-filtro `email.is_automated` em `triage_email` (retorno `not_appointment` e `suspicious_prompt_injection=False` sem invocar o LLM), o truncamento em `_MAX_TRIAGE_BODY_CHARS` (4.000 caracteres) e a privacidade do conteúdo do e-mail nas mensagens de `TriageParseError`.
- **`src/email_monitor/agent/graph.py`:**
  - Garantir que `_extract_message_text` extraia texto limpo quando `AIMessage.content` vier em `list[dict | str]` (incluindo blocos `{"type": "text", "text": "..."}`), ignorando blocos não textuais ou metadados auxiliares de raciocínio.
  - Preservar o comportamento de `add_messages`, `AIMessage.tool_calls`, `ToolMessage` e os metadados adicionais retornados por modelos Gemini (como `thought_signature`, `additional_kwargs` e `response_metadata`) durante todo o loop multi-turn em `agent_node` e `tools_node`.
  - Manter intactos os guardrails do grafo: bloqueio por `PromptInjectionToolError` (`security_blocked`), tratamento de conflito `409` (`had_conflict` -> `reply_only` sem `appointment_id`), preservação de estado em `UncertainScheduleToolError` (`review_required`) e limite `llm_max_iterations`.
- **`src/email_monitor/agent/tools.py`:**
  - Verificar a compatibilidade dos schemas Pydantic de entrada (`FindClientInput`, `RegisterClientInput`, `ListAvailableSlotsInput`, `ListMyAppointmentsInput`, `BookAppointmentInput`, `RescheduleAppointmentInput`, `CancelAppointmentInput`) com a conversão de *function calling* do `ChatGoogleGenerativeAI` via `bind_tools`, sem expor campos de `ToolContext` nem `email` em `register_client`.
- **Testes unitários (`tests/test_agent_tools.py`, `tests/test_llm_chains.py`, `tests/test_agent_graph.py`):**
  - Validar explicitamente `bind_tools` com `ChatGoogleGenerativeAI` em `test_tools_schema_isolation_and_bind_tools_compatibility`.
  - Cobrir respostas de triagem e do agente LangGraph no formato `list[dict | str]` e loops multi-turn preservando metadados Gemini (`thought_signature`/response metadata), mantendo a verificação de fronteira estrita sem imports de banco (`sqlalchemy`, `email_monitor.db`, `email_monitor.services`) em `src/email_monitor/agent/`.

## Contrato e Compatibilidade

| Componente | Comportamento Esperado com Gemini | Guardrails Preservados |
| --- | --- | --- |
| `chains.py` (`build_triage_chain`, `triage_email`) | Aceita `AIMessage.content` como `str` ou `list[dict \| str]`; extrai blocos textuais antes do JSON estrito (`EmailTriageResult`). | `email.is_automated` não chama o LLM; `TriageParseError` nunca vaza assunto/corpo do e-mail. |
| `graph.py` (`_extract_message_text`, `agent_node`, `tools_node`) | Mantém `AIMessage` integral na lista `messages` (`add_messages`), preservando `tool_calls`, `thought_signature` e `response_metadata` entre turnos; `ToolMessage` devolve `tool_call_id` consistente. | `PromptInjectionToolError` interrompe demais chamadas (`security_blocked`); conflito `409` não confirma `appointment_id`; `UncertainScheduleToolError` preserva ID conhecido e roteia para `review_required`. |
| `tools.py` (`build_scheduling_tools`) | Todos os 7 schemas Pydantic convertem sem erro em `ChatGoogleGenerativeAI.bind_tools(tools)`. | Nenhum campo de `ToolContext` exposto; nenhum import direto de banco em `src/email_monitor/agent/`. |

## Aceite

1. `tests/test_llm_chains.py` valida parsing de JSON direto, bloco Markdown e `AIMessage.content` em `list[dict | str]` (incluindo blocos mistos/não textuais e falhas com `TriageParseError` sem vazamento do corpo), mantendo o pré-filtro `is_automated` sem chamada ao modelo.
2. `tests/test_agent_graph.py` valida fluxos multi-turn com `AIMessage` no formato Gemini (`list[dict | str]`, `tool_calls`, `thought_signature`/`response_metadata` preservados no histórico passado ao próximo turno), além de bloqueio de segurança, conflito `409` e `UncertainScheduleToolError`.
3. `tests/test_agent_tools.py` valida `ChatGoogleGenerativeAI(...).bind_tools(tools)` em `test_tools_schema_isolation_and_bind_tools_compatibility` e mantém `test_agent_package_has_no_direct_database_imports` verde.
4. Suíte `pytest tests/test_llm_chains.py tests/test_agent_graph.py tests/test_agent_tools.py` (com banco descartável configurado em `TEST_DATABASE_URL` para `test_agent_tools.py`) passando integralmente.
