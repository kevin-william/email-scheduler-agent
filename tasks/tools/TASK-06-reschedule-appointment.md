# TASK-06 — Tool `reschedule_appointment`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-04-list-my-appointments.md](./TASK-04-list-my-appointments.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Permitir que o agente reagende uma consulta pertencente ao remetente para um novo horário de forma atômica no PostgreSQL (`services/appointments.py:update_appointment`), mantendo o horário original intacto se o novo horário falhar por conflito ou regra de expediente.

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
- `session: Session`
- `settings: Settings`
- `sender_email: str`
- `action_mode: Literal["dry_run", "draft", "auto_send"]`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação de ownership e existência:**
   - Executar `_, appt = _assert_client_owns_appointment(ctx, appointment_id, tool_name="reschedule_appointment", tool_args={"appointment_id": appointment_id, "new_start_time_iso": new_start_time_iso})`.
   - Caso a consulta pertença a outro cliente, `_assert_client_owns_appointment` registra automaticamente o evento completo em `email_monitor.security` + `security_events` (`rule_triggered="foreign_appointment_access"`) e lança `PromptInjectionToolError`.
2. **Validação de status atual:**
   - Se `appt.status in {"cancelled", "completed"}`, lançar `ToolException(f"Não é possível reagendar consulta com status '{appt.status}'.")`.
3. **Parse e validação do novo horário:**
   - Converter `new_start = _parse_iso_datetime(new_start_time_iso, ctx.settings)`.
   - Se `new_start <= datetime.now(ctx.settings.tz)`, lançar `ToolException("O novo horário deve estar no futuro.")`.
   - Preservar duração original: `duration = appt.end_time - appt.start_time` e `new_end = new_start + duration`.
4. **Execução no modo `dry_run`:**
   - Se `ctx.dry_run` for `True`:
     - Validar `validate_business_hours(new_start, new_end, ctx.settings)`.
     - Verificar sobreposição com outras consultas ativas (`Appointment.id != appt.id`, `Appointment.status != "cancelled"`, `end_time > utc_start`, `start_time < utc_end`).
     - Se houver conflito, lançar `ToolException` com `_format_availability_hint(ctx, new_start)`.
     - Retornar JSON simulado sem alterar a linha no banco.
5. **Atualização atômica (`draft` / `auto_send`):**
   - Montar `AppointmentUpdate(start_time=new_start, end_time=new_end, status="pending" if ctx.action_mode == "draft" else None)`.
   - Guardar `old_start_local = _to_clinic_tz(appt.start_time, ctx.settings).isoformat()`.
   - Chamar `updated = appointment_service.update_appointment(ctx.session, appt.id, payload, ctx.settings)`.
   - Mapear `DomainValidationError` -> `ToolException(str(exc))` e `ConflictError` -> `ToolException(f"Novo horário indisponível. Horários livres neste dia: {_format_availability_hint(ctx, new_start)}")`.
6. **Retorno de sucesso:**
   - Retornar JSON com `appointment_id=updated.id`, `old_start_time=old_start_local`, `new_start_time`, `new_end_time` (em fuso local) e `status=updated.status`.

---

## 5. Casos de Borda & Segurança
- **Atomicidade garantida:** se o novo horário colidir com outro agendamento, o rollback da transação mantém o horário antigo intacto no PostgreSQL.
- **Reagendamento para horário contíguo ao próprio horário antigo:** como é um `UPDATE` na mesma linha, não conflita consigo mesma no `ExcludeConstraint`.
- **Tentativa de alterar consulta de terceiros:** bloqueada no passo 1 via `_assert_client_owns_appointment` com logging completo do e-mail e argumentos na tabela `security_events`.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_reschedule_appointment_updates_slot_and_frees_old_slot`
- `test_reschedule_appointment_conflict_preserves_original_and_suggests_slots`
- `test_reschedule_appointment_dry_run_does_not_modify_db`
- `test_reschedule_appointment_blocks_cancelled_and_foreign_client`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k reschedule_appointment
```

### Rollback
Remover `RescheduleAppointmentInput` e `reschedule_appointment` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
