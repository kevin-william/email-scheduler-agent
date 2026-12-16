# TASK-02 — Tool `register_client` (via API HTTP)

- **Status:** Concluída
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-01-find-client-by-email.md](./TASK-01-find-client-by-email.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Permitir que o agente cadastre o remetente através da API FastAPI (`POST /clients`) quando ele ainda não existir, obtendo um `client_id` válido para futuras chamadas a `POST /appointments`.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`RegisterClientInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `name` | `str` | Sim (`min_length=1`, `max_length=150`) | `"Nome completo do cliente."` |
| `phone` | `str \| None` | Não (`max_length=40`) | `"Telefone ou WhatsApp se informado no e-mail."` |
| `notes` | `str \| None` | Não | `"Observações relevantes informadas pelo cliente."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`
- `sender_email: str` *(o campo `email` nunca é aceito do LLM; é sempre fixado em `ctx.sender_email`)*
- `sender_name: str`
- `action_mode: Literal["dry_run", "draft", "auto_send"]`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Checagem idempotente inicial via API:**
   - Chamar `existing = _fetch_sender_client(ctx)` (`GET /clients?email=...`).
   - Se `existing is not None`, retornar JSON:
     `{"created": false, "already_existed": true, "client_id": existing["id"], "name": existing["name"], "email": existing["email"]}`.
2. **Normalização e validação do nome:**
   - `clean_name = name.strip() or ctx.sender_name`.
   - Se vazio, lançar `ToolException("Não foi possível cadastrar o cliente sem um nome válido.")`.
3. **Tratamento de `dry_run`:**
   - Se `ctx.dry_run` for `True`:
     - **Não** chamar `POST /clients`.
     - Retornar JSON simulado: `{"dry_run": true, "created": false, "client_id": 0, "name": clean_name, "email": ctx.sender_email, "message": "[DRY-RUN] Cliente validado; POST /clients não executado."}`.
4. **Persistência via API (`draft` ou `auto_send`):**
   - Chamar `resp = _api_request(ctx, "POST", "/clients", json={"name": clean_name, "email": ctx.sender_email, "phone": phone, "notes": notes})`.
   - Se `resp.status_code == 409`: consultar novamente `_fetch_sender_client(ctx)` e retornar como `already_existed=True`.
   - Se `resp.status_code != 201`: lançar `ToolException(f"Falha ao cadastrar cliente na API: {_extract_error_detail(resp)}")`.
   - Ler `created = resp.json()`.
5. **Retorno de sucesso:**
   - Retornar JSON com `created=True`, `client_id=created["id"]`, `name=created["name"]`, `email=created["email"]`.

---

## 5. Casos de Borda & Segurança
- **E-mail forjado no corpo da mensagem:** o LLM não controla o campo `email` do `POST /clients`.
- **Concorrência (`409`):** tratada de forma idempotente via `GET /clients?email=...`.
- **Modo `dry_run`:** nenhum `POST /clients` é disparado.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_register_client_posts_to_api_and_returns_id`
- `test_register_client_is_idempotent_when_exists_or_409`
- `test_register_client_dry_run_does_not_call_post`
- `test_register_client_empty_name_without_sender_name_raises`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k register_client
```

### Rollback
Remover `RegisterClientInput` e `build_register_client_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
