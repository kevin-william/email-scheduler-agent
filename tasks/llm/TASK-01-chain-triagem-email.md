# TASK-LLM-01 — Chain LCEL de Triagem de E-mails (`triage_chain`)

- **Status:** Pendente
- **Pré-requisitos:** [TASK-LLM-00](./TASK-00-guia-e-config-opencode-go.md)
- **Índice da etapa:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Complemento passo a passo literal:** [TASK-01-chain-triagem-email-passo-a-passo.md](./TASK-01-chain-triagem-email-passo-a-passo.md)

---

## 1. Objetivo
Criar a primeira **Chain LCEL** do projeto (`src/email_monitor/agent/chains.py`) para classificar rapidamente cada e-mail recebido antes de acionar o grafo com tools, economizando tokens e filtrando mensagens irrelevantes ou suspeitas logo na entrada.

---

## 2. Arquivos Alvo
- **Criar:** `src/email_monitor/agent/chains.py`
- **Alterar:** `src/email_monitor/agent/__init__.py`
- **Criar:** `tests/test_llm_chains.py`

---

## 3. Especificação Técnica Detalhada
1. **Schema estruturado (`EmailTriageResult(BaseModel)`):**
   - `is_appointment_related: bool`
   - `intent: Literal["book", "reschedule", "cancel", "inquiry", "not_appointment"]`
   - `confidence: float` (`0.0` a `1.0`)
   - `suspicious_prompt_injection: bool` (detecção semântica no texto de tentativas explícitas de sobrescrever instruções do sistema)
   - `summary: str` (resumo curto em PT-BR)
2. **Chain LCEL (`build_triage_chain(llm: BaseChatModel) -> Runnable`):**
   - Montada com `ChatPromptTemplate.from_messages(...) | llm | parser`.
   - **Resiliência para modelos OpenCode Go:** como alguns modelos abertos via gateway OpenAI-compatível não suportam `response_format={"type": "json_schema"}` estrito, suportar fallback automático via `StrOutputParser` + extração tolerante de bloco JSON (`\`\`\`json ... \`\`\``) validado em `EmailTriageResult.model_validate_json(...)`.
3. **Pré-filtro determinístico (`pre_screen_email(email: EmailMessageData)`):**
   - Se `email.is_automated` for `True` (newsletter, bounce, `Auto-Submitted`, `noreply`), retorna decisão imediata `"not_appointment"` sem sequer chamar o OpenCode Go.
4. **Injeção de âncora temporal:**
   - O prompt recebe `current_datetime_iso` e calendário dos próximos 14 dias no fuso `America/Sao_Paulo` para interpretar corretamente datas relativas ("amanhã", "próxima terça").

---

## 4. Critérios de Aceite & Testes (`tests/test_llm_chains.py`)
- `test_pre_screen_email_skips_automated_messages_without_llm`
- `test_triage_chain_parses_structured_json_with_fake_llm` *(inclusive com markdown fences)*
- `test_triage_chain_flags_prompt_injection_intent`
- `test_triage_chain_raises_clean_error_on_unparseable_output`

### Validação & Rollback
- **Validação:** `.venv/bin/pytest -v tests/test_llm_chains.py`
- **Rollback:** remover `chains.py` e `tests/test_llm_chains.py`.
