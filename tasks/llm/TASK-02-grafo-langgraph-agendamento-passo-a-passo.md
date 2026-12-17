# Complemento Passo a Passo Literal — `TASK-LLM-02` (Grafo LangGraph)

> **Uso deste arquivo:** guia literal, passo a passo, para implementar a [TASK-02-grafo-langgraph-agendamento.md](./TASK-02-grafo-langgraph-agendamento.md).  
> **Restrição arquitetural:** nenhum arquivo em `src/email_monitor/agent/` pode importar `sqlalchemy`, `email_monitor.db` ou `email_monitor.services`.

---

## Passo 1 — Criar o arquivo `graph.py`
1. Crie o arquivo `graph.py` dentro da pasta `src/email_monitor/agent/`.
2. Importe no topo (`from __future__ import annotations`):
   - Da biblioteca padrão: `datetime` (`datetime`), `Annotated`, `Any`, `TypedDict` (`typing`).
   - Do Pydantic: `BaseModel`, `Field`.
   - Do LangChain Core: `BaseChatModel` (`langchain_core.language_models`), `AIMessage`, `BaseMessage`, `HumanMessage`, `SystemMessage`, `ToolMessage` (`langchain_core.messages`).
   - Do LangGraph: `END`, `START`, `StateGraph` (`langgraph.graph`), `add_messages` (`langgraph.graph.message`), `GraphRecursionError` (`langgraph.errors`).
   - Do pacote local `agent`: `EmailTriageResult`, `build_temporal_anchor`, `triage_email` (de `chains.py`), `ToolContext` (de `context.py`), `PromptInjectionToolError`, `record_prompt_injection` (de `security.py`), `build_scheduling_tools` (de `tools.py`).
   - Da biblioteca `gmail-client`: `EmailMessageData` (`gmail_client.models`).

---

## Passo 2 — Criar o modelo `AgentOutcome` em `graph.py`
1. Crie a classe `AgentOutcome` herdando de `BaseModel` (Pydantic).
2. Defina os campos exatos:
   - `intent: str = "not_appointment"`
   - `should_reply: bool = False`
   - `reply_subject: str = ""`
   - `reply_body: str = ""`
   - `target_folder: str = ""`
   - `security_blocked: bool = False`
   - `security_reason: str | None = None`
   - `appointment_id: int | None = None`

---

## Passo 3 — Criar o estado do grafo `AgentGraphState` em `graph.py`
1. Crie a classe `AgentGraphState` herdando de `TypedDict`.
2. Defina os campos exatos:
   - `email_subject: str`
   - `email_body: str`
   - `messages: Annotated[list[BaseMessage], add_messages]`
   - `triage: EmailTriageResult | None`
   - `security_blocked: bool`
   - `security_reason: str | None`
   - `outcome: AgentOutcome | None`

---

## Passo 4 — Criar a função auxiliar `resolve_target_folder` em `graph.py`
1. Crie a função `resolve_target_folder(action_mode: str, *, security_blocked: bool, should_reply: bool) -> str`:
   - Se `security_blocked`: retorne `"Consultas/Quarentena"`.
   - Se `not should_reply`: retorne `""` em `dry_run` ou `"Consultas/Ignorados"` nos demais modos.
   - Se `action_mode == "dry_run"`: retorne `""`.
   - Se `action_mode == "draft"`: retorne `"Consultas/Pendentes"`.
   - Se `action_mode == "auto_send"`: retorne `"Consultas/Agendados"`.

---

## Passo 5 — Criar a função auxiliar `build_agent_system_prompt` em `graph.py`
1. Crie a função `build_agent_system_prompt(ctx: ToolContext, clinic_name: str, temporal_anchor: str) -> str`.
2. O texto retornado deve instruir o modelo com clareza:
   - Nome da clínica (`clinic_name`) e `ctx.action_mode` atual.
   - O `temporal_anchor` (data/hora atual + próximos 14 dias) para converter expressões relativas em ISO-8601 com offset.
   - Fluxo recomendado de uso das tools (`find_client_by_email` → `register_client` se necessário → `list_available_appointment_slots` / `list_my_appointments` → `book_appointment` / `reschedule_appointment` / `cancel_appointment`).
   - Proibição explícita de acionar dados de terceiros e instrução de responder em português cordial e objetivo no último turno (sem `tool_calls`).

---

## Passo 6 — Criar a função construtora do grafo `build_scheduling_graph` em `graph.py`
1. Crie a função `build_scheduling_graph` que recebe:
   - `llm: BaseChatModel`
   - `ctx: ToolContext`
   - `email: EmailMessageData`
   - `*, clinic_name: str = "Consultorio Exemplo"`
   - `now: datetime | None = None`
   - Retorno: grafo compilado (`CompiledStateGraph`).
2. Dentro de `build_scheduling_graph`:
   - Crie `tools = build_scheduling_tools(ctx)` e `tools_by_name = {t.name: t for t in tools}`.
   - Crie `llm_with_tools = llm.bind_tools(tools)`.
   - Gere `temporal_anchor = build_temporal_anchor(now=now, timezone_name=ctx.timezone)`.
   - Defina os **6 nós internos** com suas assinaturas `def <nome>(state: AgentGraphState) -> dict[str, Any]`:

   1. **`triage_node(state)`**:
      - Chame `triage = triage_email(email, llm, timezone_name=ctx.timezone, now=now)`.
      - Se `triage.suspicious_prompt_injection`:
        - Chame `record_prompt_injection(ctx, rule_triggered="input_prompt_injection_detected", tool_name="triage_chain", tool_arguments={"summary": triage.summary}, attempted_target="system_prompt_override", severity="CRITICAL", detection_layer="input_scanner", action_taken="aborted_before_agent_loop")`.
        - Retorne `{"triage": triage, "security_blocked": True, "security_reason": triage.summary}`.
      - Caso contrário, retorne `{"triage": triage}`.

   2. **`agent_node(state)`**:
      - Se `not state["messages"]`, monte lista inicial `[SystemMessage(content=build_agent_system_prompt(ctx, clinic_name, temporal_anchor)), HumanMessage(content=f"Remetente: {email.sender_name} <{email.sender_email}>\nAssunto: {email.subject}\n\n{email.body_text[:4000]}")]`.
      - Senão, use `state["messages"]`.
      - Chame `ai_message = llm_with_tools.invoke(prompt_messages)`.
      - Retorne `{"messages": [ai_message]}`.

   3. **`tools_node(state)`**:
      - Pegue `last_msg = state["messages"][-1]`.
      - Crie `tool_messages: list[ToolMessage] = []`.
      - Para cada `tc` em `getattr(last_msg, "tool_calls", [])`:
        - Busque `selected = tools_by_name.get(tc["name"])`. Se `None`, anexe `ToolMessage(content=f"Tool desconhecida: {tc['name']}", tool_call_id=tc["id"])` e continue.
        - Dentro de `try`: execute `result = selected.invoke(tc["args"])` e adicione `ToolMessage(content=str(result), tool_call_id=tc["id"])`.
        - No `except PromptInjectionToolError as exc`: **pare imediatamente** e retorne `{"messages": tool_messages, "security_blocked": True, "security_reason": str(exc)}` (não chame mais nenhuma tool nem volte ao LLM!).
      - Retorne `{"messages": tool_messages}`.

   4. **`finalize_skip_node(state)`**:
      - `triage = state["triage"]`
      - Retorne `{"outcome": AgentOutcome(intent=triage.intent if triage else "not_appointment", should_reply=False, target_folder=resolve_target_folder(ctx.action_mode, security_blocked=False, should_reply=False))}`.

   5. **`security_abort_node(state)`**:
      - Retorne `{"outcome": AgentOutcome(intent="security_blocked", should_reply=False, target_folder=resolve_target_folder(ctx.action_mode, security_blocked=True, should_reply=False), security_blocked=True, security_reason=state.get("security_reason") or "Prompt injection detected.")}`.

   6. **`finalize_reply_node(state)`**:
      - Extraia o texto da última `AIMessage` em `state["messages"]` para `reply_body`.
      - Monte `reply_subject = email.subject if email.subject.lower().startswith("re:") else f"Re: {email.subject}"`.
      - Tente extrair o último `appointment_id` retornado em JSON nos `ToolMessage`s (caso exista).
      - Retorne `{"outcome": AgentOutcome(intent=state["triage"].intent if state["triage"] else "inquiry", should_reply=bool(reply_body.strip()), reply_subject=reply_subject, reply_body=reply_body.strip(), target_folder=resolve_target_folder(ctx.action_mode, security_blocked=False, should_reply=bool(reply_body.strip())), appointment_id=last_appt_id)}`.

3. **Conecte as arestas no `StateGraph(AgentGraphState)`:**
   - `START` → `triage`
   - Aresta condicional saindo de `triage`:
     - Se `state.get("security_blocked")`: `"security_abort"`
     - Se `state["triage"] and not state["triage"].is_appointment_related`: `"finalize_skip"`
     - Senão: `"agent"`
   - Aresta condicional saindo de `agent`:
     - Se última mensagem tiver `tool_calls`: `"tools"`
     - Senão: `"finalize_reply"`
   - Aresta condicional saindo de `tools`:
     - Se `state.get("security_blocked")`: `"security_abort"`
     - Senão: `"agent"`
   - `finalize_skip` → `END`, `security_abort` → `END`, `finalize_reply` → `END`.
   - Retorne `builder.compile()`.

---

## Passo 7 — Criar a função de entrada `run_scheduling_agent` em `graph.py`
1. Crie a função `run_scheduling_agent(llm: BaseChatModel, ctx: ToolContext, email: EmailMessageData, *, clinic_name: str = "Consultorio Exemplo", max_iterations: int = 8, now: datetime | None = None) -> AgentOutcome`.
2. Comportamento:
   - Compile o grafo com `build_scheduling_graph(llm, ctx, email, clinic_name=clinic_name, now=now)`.
   - Execute `final_state = graph.invoke(initial_state, config={"recursion_limit": max_iterations * 2})` dentro de `try ... except GraphRecursionError`.
   - Se ocorrer `GraphRecursionError`: retorne `AgentOutcome(intent="review_required", should_reply=False, target_folder="Consultas/Revisao" if not ctx.dry_run else "")`.
   - Retorne `final_state["outcome"]`.

---

## Passo 8 — Exportar símbolos em `src/email_monitor/agent/__init__.py`
1. Importe e adicione ao `__all__`: `AgentGraphState`, `AgentOutcome`, `build_scheduling_graph`, `run_scheduling_agent`.

---

## Passo 9 — Criar `tests/test_agent_graph.py`
1. Crie um `FakeScriptedChatModel(BaseChatModel)` que aceite uma fila de `AIMessage`s (suportando `bind_tools` retornando `self` e contando chamadas).
2. Implemente os 4 testes exigidos:
   - `test_graph_skips_non_appointment_email_without_calling_tools`
   - `test_graph_books_new_client_through_tool_loop_in_draft_mode`
   - `test_graph_recovers_from_409_conflict_and_suggests_alternative`
   - `test_graph_aborts_immediately_on_prompt_injection_tool_error`

---

## Passo 10 — Validar e commitar atomicamente
1. Rode:
   ```bash
   .venv/bin/pytest -v tests/test_agent_graph.py
   .venv/bin/pytest -v libs/gmail-client/tests tests
   ```
2. Atualize o status em [TASK-02-grafo-langgraph-agendamento.md](./TASK-02-grafo-langgraph-agendamento.md) para `Concluída`.
3. Commit atômico:
   ```bash
   git add src/email_monitor/agent/__init__.py src/email_monitor/agent/graph.py tests/test_agent_graph.py tasks/llm/TASK-02-grafo-langgraph-agendamento.md
   git commit -m "feat(llm): implement TASK-LLM-02 LangGraph scheduling orchestrator"
   ```
