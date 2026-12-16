# TASK-04 — Tool `list_my_appointments` (via API HTTP)

- **Status:** Concluída
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-01-find-client-by-email.md](./TASK-01-find-client-by-email.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Listar via API FastAPI (`GET /appointments?client_id=...`) apenas as consultas vinculadas ao remetente autenticado (`ctx.sender_email`).

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`ListMyAppointmentsInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `include_cancelled` | `bool` | Não (default `False`) | `"Se true, inclui também consultas com status cancelled."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`
- `sender_email: str`
- `timezone: str`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Localizar cliente do remetente via API:**
   - Chamar `client = _fetch_sender_client(ctx)` (`GET /clients?email=...`).
   - Se `client is None`, retornar JSON `{"client_found": false, "appointments": [], "message": "Remetente ainda não possui cadastro nem consultas."}`.
2. **Consultar agendamentos via API:**
   - Chamar `resp = _api_request(ctx, "GET", "/appointments", params={"client_id": client["id"], "limit": 50})`.
   - Se `resp.status_code != 200`, lançar `ToolException(f"Erro ao listar consultas na API: {_extract_error_detail(resp)}")`.
   - `rows = resp.json()`.
3. **Filtrar e formatar no fuso `ctx.tz`:**
   - Se `not include_cancelled`, filtrar `row["status"] != "cancelled"`.
   - Converter `start_time` e `end_time` para `ctx.tz` e retornar JSON com `client_id`, `count` e `appointments` (`appointment_id`, `title`, `reason`, `start_time`, `end_time`, `status`).

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_list_my_appointments_isolates_sender_via_api`
- `test_list_my_appointments_filters_cancelled_by_default`
- `test_list_my_appointments_unknown_sender_returns_empty`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k list_my_appointments
```

### Rollback
Remover `ListMyAppointmentsInput` e `build_list_my_appointments_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
