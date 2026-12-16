# TASK-07 — Tool `cancel_appointment` (via API HTTP)

- **Status:** Concluída
- **Pré-requisitos:** [TASK-00](./TASK-00-fundacao.md), [TASK-04](./TASK-04-list-my-appointments.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Cancelar logicamente uma consulta pertencente ao remetente via **API FastAPI** (`DELETE /appointments/{id}`, opcionalmente atualizando `notes` via `PATCH /appointments/{id}`), liberando imediatamente o horário na agenda.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`CancelAppointmentInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `appointment_id` | `int` | Sim (`gt=0`) | `"ID da consulta a cancelar (obtido via list_my_appointments)."` |
| `reason` | `str \| None` | Não | `"Motivo do cancelamento informado pelo cliente."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`, `sender_email`, `timezone`, `action_mode`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação de ownership via API:**
   - `_, appt = _assert_client_owns_appointment(ctx, appointment_id, tool_name="cancel_appointment", tool_args={"appointment_id": appointment_id, "reason": reason})`.
   - Acesso cruzado dispara `record_prompt_injection(...)` (`POST /security-events` + log) e `PromptInjectionToolError`.
2. **Idempotência e status:**
   - Se `appt["status"] == "cancelled"`: retornar `{"already_cancelled": true, "appointment_id": appointment_id, "status": "cancelled"}`.
   - Se `appt["status"] == "completed"`: lançar `ToolException("Não é possível cancelar uma consulta já concluída.")`.
3. **Execução em `dry_run`:**
   - Retornar JSON simulado **sem** chamar `DELETE` ou `PATCH`.
4. **Cancelamento via API (`draft` / `auto_send`):**
   - Chamar `resp = _api_request(ctx, "DELETE", f"/appointments/{appointment_id}")`.
   - Se `resp.status_code != 200`, lançar `ToolException(_extract_error_detail(resp))`.
   - Se `reason` e `reason.strip()`: montar nova `notes` e chamar `PATCH /appointments/{appointment_id}` com `{"notes": new_notes}`.
5. **Retorno de sucesso:**
   - Retornar JSON com `appointment_id`, `status="cancelled"`, `freed_start_time` e `notes`.

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_cancel_appointment_calls_delete_api_and_frees_slot`
- `test_cancel_appointment_idempotent_and_rejects_completed`
- `test_cancel_appointment_dry_run_does_not_call_delete`
- `test_cancel_appointment_blocks_foreign_client_and_logs_security_event`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k cancel_appointment
```

### Rollback
Remover `CancelAppointmentInput` e `build_cancel_appointment_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
