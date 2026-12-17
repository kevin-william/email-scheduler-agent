# TASK-LLM-02 — Grafo LangGraph de Agendamento + `build_scheduling_tools`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md), [TASK-LLM-01](./TASK-01-chain-triagem-email.md), [Tools TASK-08](../tools/TASK-08-fabrica-e-suite-integrada.md)
- **Índice da etapa:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Complemento passo a passo literal:** [TASK-02-grafo-langgraph-agendamento-passo-a-passo.md](./TASK-02-grafo-langgraph-agendamento-passo-a-passo.md)

---

## 1. Objetivo
Construir o agente orquestrador em **LangGraph (`StateGraph`)** que recebe um e-mail, executa a triagem, conduz o ciclo `agent ↔ tools` usando as 7 tools de [tools.py](../../src/email_monitor/agent/tools.py), interrompe imediatamente qualquer tentativa de *prompt injection* e entrega um resultado estruturado (`AgentOutcome`) para o despachante.

---

## 2. Arquivos Alvo
- **Criar:** `src/email_monitor/agent/graph.py`
- **Alterar:** `src/email_monitor/agent/__init__.py`
- **Criar:** `tests/test_agent_graph.py`

---

## 3. Desenho do Grafo (`StateGraph`)

```text
[START] ──► [triage_node]
                 │
                 ├── (not_appointment) ──────────────────────────► [finalize_skip] ──► [END]
                 ├── (suspicious_prompt_injection) ──────────────► [security_abort] ─► [END]
                 └── (appointment_related) ──► [agent_node] ◄───┐
                                                    │           │
                                      (tool_calls?) ┴─► [tools_node]
                                          │                 │ (PromptInjectionToolError)
                                      (sem tools)           └────► [security_abort] ─► [END]
                                          ▼
                                   [finalize_reply] ──► [END]
```

### Especificação dos Nós e Estado
1. **`AgentGraphState(TypedDict)`:**
   - `email_subject: str`, `email_body: str`
   - `messages: Annotated[list[BaseMessage], add_messages]`
   - `triage: EmailTriageResult | None`
   - `security_blocked: bool`
   - `security_reason: str | None`
   - `outcome: AgentOutcome | None` (`intent`, `should_reply`, `reply_subject`, `reply_body`, `target_folder`, `security_blocked`)
2. **`triage_node`:** roda `triage_chain`; se `suspicious_prompt_injection=True`, registra incidente via `record_prompt_injection(ctx, detection_layer="input_scanner", ...)` e roteia para `security_abort`.
3. **`agent_node`:** invoca `llm.bind_tools(tools)` com system prompt contendo regras da clínica, âncora temporal de 14 dias e o `action_mode` atual.
4. **`tools_node`:** executa cada `tool_call` via `tools_by_name[name].invoke(args)`. Se capturar `PromptInjectionToolError`, marca `security_blocked=True` (o evento já foi gravado em `POST /security-events` pelo guardrail da tool) e desvia para `security_abort` **sem** voltar ao LLM.
5. **`finalize_reply`:** gera `AgentOutcome` garantindo `reply_subject` preservando a thread e `target_folder` (`Consultas/Pendentes` em `draft`, `Consultas/Agendados` em `auto_send`, `""` em `dry_run`).
6. **Proteção anti-loop:** `recursion_limit` configurável (`settings.llm_max_iterations * 2`); ao atingir o limite, encaminha para revisão humana (`should_reply=False`, `target_folder="Consultas/Revisao"`).

---

## 4. Critérios de Aceite & Testes (`tests/test_agent_graph.py`)
Usa `FakeToolCallingModel` (ou `BaseChatModel` determinístico) + `TestClient(app)` conectado ao PostgreSQL containerizado:
- `test_graph_skips_non_appointment_email_without_calling_tools`
- `test_graph_books_new_client_through_tool_loop_in_draft_mode` *(chama `find_client_by_email` -> `register_client` -> `list_available_appointment_slots` -> `book_appointment` e produz `AgentOutcome`)*
- `test_graph_recovers_from_409_conflict_and_suggests_alternative`
- `test_graph_aborts_immediately_on_prompt_injection_tool_error` *(verifica `security_blocked=True`, `should_reply=False` e registro em `GET /security-events`)*

### Validação & Rollback
- **Validação:** `.venv/bin/pytest -v tests/test_agent_graph.py`
- **Rollback:** remover `graph.py` e `tests/test_agent_graph.py`.
