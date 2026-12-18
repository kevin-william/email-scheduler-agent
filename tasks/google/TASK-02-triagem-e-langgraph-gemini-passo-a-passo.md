# Passo a passo — TASK-GOOGLE-02

[Especificação da compatibilidade Gemini](./TASK-02-triagem-e-langgraph-gemini.md)

1. **Normalizar blocos de conteúdo na triagem (`src/email_monitor/agent/chains.py`):**
   - Substitua `StrOutputParser()` na composição de `build_triage_chain(llm)` por uma função/etapa `RunnableLambda` dedicada (ex.: `_extract_triage_text`) que receba a saída do modelo (`BaseMessage`/`AIMessage`, `str` ou `list`) antes de `_parse_triage_output`.
   - Quando `content` for `list[dict | str]`, concatene apenas os trechos textuais (`str` ou `dict` com `text` em string, ignorando blocos sem texto ou não textuais como blocos de raciocínio), devolvendo string vazia se não houver texto aproveitável para que `_parse_triage_output` levante `TriageParseError`.
   - Mantenha intactos: o pré-filtro `if email.is_automated:` em `triage_email` (retorno imediato sem invocar a chain), o fatiamento `email.body_text[:_MAX_TRIAGE_BODY_CHARS]`, a validação estrita de `EmailTriageResult` e as mensagens curtas de `TriageParseError` sem incluir assunto, corpo ou payload sensível.

2. **Validar extração textual e preservação de metadados no grafo (`src/email_monitor/agent/graph.py`):**
   - Revise `_extract_message_text(message)` para garantir que `AIMessage.content` em `list[dict | str]` extraia somente blocos textuais (ignorando blocos auxiliares de pensamento/assinatura que não representem a resposta final ao paciente, mantendo compatibilidade com `{"type": "text", "text": "..."}` e `{"text": "..."}`).
   - Em `agent_node` e `add_messages`, assegure que o `AIMessage` retornado por `llm.bind_tools(tools).invoke(state["messages"])` seja anexado integralmente ao histórico (`"messages": [ai_message]`), preservando `tool_calls`, `additional_kwargs`, `response_metadata` e metadados Gemini como `thought_signature` nos turnos subsequentes.
   - Em `tools_node`, confirme que a extração de `call.get("id")`, `call.get("name")` e `call.get("args")` e a devolução de `ToolMessage(content=..., tool_call_id=..., name=...)` funcionam com `AIMessage.tool_calls` geradas pelo `ChatGoogleGenerativeAI` e preservam exatamente o tratamento de `PromptInjectionToolError`, conflito `409` (`had_conflict`) e `UncertainScheduleToolError` (mantendo `exc.appointment_id` ou `confirmed_id`).

3. **Verificar schemas Pydantic das tools (`src/email_monitor/agent/tools.py`):**
   - Inspecione os modelos `FindClientInput`, `RegisterClientInput`, `ListAvailableSlotsInput`, `ListMyAppointmentsInput`, `BookAppointmentInput`, `RescheduleAppointmentInput` e `CancelAppointmentInput` quanto à conversão para *function declarations* do `ChatGoogleGenerativeAI.bind_tools(tools)`.
   - Caso alguma anotação ou constraint de schema gere incompatibilidade na serialização nativa do `langchain-google-genai`, ajuste de forma mínima mantendo a validação estrita, as descrições e o isolamento total de `ToolContext` (e ausência de `email` em `RegisterClientInput`).
   - Não introduza nenhum import de `sqlalchemy`, `email_monitor.db` ou `email_monitor.services` dentro de `src/email_monitor/agent/`.

4. **Atualizar testes de isolamento e `bind_tools` (`tests/test_agent_tools.py`):**
   - Em `test_tools_schema_isolation_and_bind_tools_compatibility`, mantenha a validação de schemas e o binding com `ChatOpenAI`, e adicione validação explícita com `ChatGoogleGenerativeAI(..., google_api_key="test-key").bind_tools(tools)`, verificando que todas as 7 tools são vinculadas com sucesso sem erro de schema e sem vazar campos de `ToolContext`.
   - Mantenha `test_agent_package_has_no_direct_database_imports` passando sem alterações de relaxamento.

5. **Expandir testes da chain de triagem (`tests/test_llm_chains.py`):**
   - Adicione casos para `AIMessage(content=[{"type": "text", "text": "..."}])` (JSON direto e bloco Markdown fenced), lista mista `list[dict | str]` (incluindo blocos auxiliares sem texto útil junto a bloco textual) e lista sem texto válido levantando `TriageParseError` sem vazar o conteúdo do e-mail.
   - Confirme que `test_triage_email_skips_llm_when_automated` segue passando com zero chamadas ao modelo.

6. **Expandir testes do grafo LangGraph (`tests/test_agent_graph.py`):**
   - Adicione cenários com `AIMessage` no formato retornado pelo Gemini: triagem e resposta final em `list[dict | str]`, e loop multi-turn com `tool_calls` carregando metadados (`additional_kwargs` / `response_metadata` / `thought_signature` em blocos) verificando que o histórico recebido na chamada seguinte do modelo preserva a `AIMessage` original e os `ToolMessage` correspondentes.
   - Valide também que esses formatos de mensagem convivem corretamente com conflito `409`, `PromptInjectionToolError` e `UncertainScheduleToolError`.

7. **Executar os testes direcionados:**
   - Rode `.venv/bin/pytest tests/test_llm_chains.py tests/test_agent_graph.py` (sem banco) e `.venv/bin/pytest tests/test_agent_tools.py` (com `TEST_DATABASE_URL` apontando para o banco de testes descartável) para confirmar aprovação integral.
