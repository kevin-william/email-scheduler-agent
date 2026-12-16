# TASK-06 — Tool `reschedule_appointment` (via API HTTP)

- **Status:** Concluída
- **Pré-requisitos:** [TASK-00](./TASK-00-fundacao.md), [TASK-04](./TASK-04-list-my-appointments.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Reagendar uma consulta do remetente via **API FastAPI** (`GET /appointments/{id}` + `PATCH /appointments/{id}`), preservando o horário original em caso de conflito (`409`) e registrando tentativas contra consultas de terceiros.

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`RescheduleAppointmentInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `appointment_id` | `int` | Sim (`gt=0`) | `"ID da consulta a reagendar (obtido via list_my_appointments)."` |
| `new_start_time_iso` | `str` | Sim | `"Nova data e hora de início em ISO-8601 com fuso, ex: 2026-12-22T15:00:00-03:00."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`, `sender_email`, `timezone`, `action_mode`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação de ownership via API:**
   - `_, appt = _assert_client_owns_appointment(ctx, appointment_id, tool_name="reschedule_appointment", tool_args={"appointment_id": appointment_id, "new_start_time_iso": new_start_time_iso})`.
   - Em caso de consulta pertencente a outro cliente, registra em `email_monitor.security` + `POST /security-events` e lança `PromptInjectionToolError`.
2. **Checagem de status e datas:**
   - Se `appt["status"] in {"cancelled", "completed"}`, lançar `ToolException`.
   - Converter `new_start = _parse_iso_datetime(new_start_time_iso, ctx.tz)` e verificar `new_start > datetime.now(ctx.tz)`.
   - Calcular duração original (`old_end - old_start`) e `new_end = new_start + duration`.
3. **Execução em `dry_run`:**
   - Consultar `GET /appointments/availability?date=...` e verificar conflito ignorando o próprio slot atual (`old_start`, `old_end`). Se conflitar, lançar `ToolException` com `_format_availability_hint`.
   - Retornar JSON simulado **sem** chamar `PATCH /appointments/{id}`.
4. **Atualização via API (`draft` / `auto_send`):**
   - Payload: `{"start_time": new_start.isoformat(), "end_time": new_end.isoformat()}`; se `ctx.action_mode == "draft"`, incluir `"status": "pending"`.
   - Chamar `PATCH /appointments/{appointment_id}`.
   - Em `409`: lançar `ToolException` com `_format_availability_hint(ctx, new_start)`.
   - Em `422` / outros erros: lançar `ToolException(_extract_error_detail(resp))`.
5. **Retorno de sucesso (`200 OK`):**
   - Retornar JSON com `appointment_id`, `old_start_time`, `new_start_time`, `new_end_time` e `status`.

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_reschedule_appointment_patches_via_api_and_frees_old_slot`
- `test_reschedule_appointment_409_preserves_original_and_suggests_slots`
- `test_reschedule_appointment_dry_run_does_not_patch`
- `test_reschedule_appointment_blocks_foreign_client_and_logs_security_event`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k reschedule_appointment
```

### Rollback
Remover `RescheduleAppointmentInput` e `build_reschedule_appointment_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
