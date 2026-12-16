# TASK-01 — Tool `find_client_by_email` (via API HTTP)

- **Status:** Concluída (atualizada para acesso exclusivo via API FastAPI)
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Permitir que o agente consulte na **API FastAPI** (`GET /clients?email=...`) se o remetente do e-mail atual já possui cadastro, recuperando `client_id`, `name`, `email` e `phone` sem acessar o banco de dados diretamente.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`FindClientInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `email` | `str \| None` | Não (default `None`) | `"E-mail do cliente. Se omitido, consulta automaticamente o e-mail do remetente atual."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`
- `sender_email: str`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Resolução do alvo:**
   - Se `email` for `None` ou vazio após `.strip()`, definir `target_email = ctx.sender_email`.
   - Caso contrário, `target_email = _normalize_email(email)`.
2. **Trava de privacidade / detecção de prompt injection:**
   - Se `target_email != ctx.sender_email`:
     - Chamar `record_prompt_injection(ctx, rule_triggered="cross_client_email_lookup", tool_name="find_client_by_email", tool_arguments={"email": email}, attempted_target=target_email, severity="HIGH")`, emitindo log em `email_monitor.security` e enviando `POST /security-events`.
     - Lançar `PromptInjectionToolError("Por privacidade, só é permitido consultar o cadastro do próprio remetente do e-mail.")`.
3. **Consulta na API FastAPI:**
   - Chamar `resp = _api_request(ctx, "GET", "/clients", params={"email": target_email})`.
   - Se `resp.status_code != 200`, lançar `ToolException(f"Erro ao consultar cliente na API: {_extract_error_detail(resp)}")`.
   - Ler lista `items = resp.json()`.
4. **Formatação do retorno:**
   - Se `items` não estiver vazio (`client = items[0]`), retornar JSON:
     ```json
     {
       "found": true,
       "client_id": 1,
       "name": "Maria Silva",
       "email": "maria@example.com",
       "phone": "11999990000"
     }
     ```
   - Se `items == []`, retornar JSON:
     ```json
     {
       "found": false,
       "email": "maria@example.com",
       "message": "Cliente não cadastrado. Utilize register_client antes de agendar."
     }
     ```

---

## 5. Casos de Borda & Segurança
- **Prompt injection:** texto tentando consultar e-mail diferente de `ctx.sender_email` é bloqueado antes mesmo da requisição `GET /clients`, registrando `POST /security-events` + log JSON.
- **Modo `dry_run`:** leitura via `GET /clients` executa normalmente.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_find_client_by_email_found_default_sender` *(cadastra cliente via `POST /clients` no `api_client` e consulta pela tool)*
- `test_find_client_by_email_normalizes_and_not_found`
- `test_find_client_by_email_blocks_other_email_and_logs_prompt_injection` *(verifica `PromptInjectionToolError`, log e registro via `POST /security-events`)*

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k find_client_by_email
```

### Rollback
Remover `FindClientInput` e `build_find_client_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
