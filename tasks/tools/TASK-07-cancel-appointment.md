# TASK-07 — Tool `cancel_appointment`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-04-list-my-appointments.md](./TASK-04-list-my-appointments.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Cancelar logicamente (`status = 'cancelled'`) uma consulta pertencente ao remetente, preservando o registro histórico e liberando imediatamente o horário no PostgreSQL (graças ao índice parcial `WHERE status <> 'cancelled'` da `ExcludeConstraint`).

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
- `session: Session`
- `settings: Settings`
- `sender_email: str`
- `action_mode: Literal["dry_run", "draft", "auto_send"]`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação de ownership e existência:**
   - Executar `_, appt = _assert_client_owns_appointment(ctx, appointment_id, tool_name="cancel_appointment", tool_args={"appointment_id": appointment_id, "reason": reason})`.
   - Caso a consulta pertença a outro cliente, `_assert_client_owns_appointment` registra automaticamente o evento completo em `email_monitor.security` + `security_events` (`rule_triggered="foreign_appointment_access"`) e lança `PromptInjectionToolError`.
2. **Checagem de status e idempotência:**
   - Se `appt.status == "cancelled"`, retornar JSON idempotente:
     `{"already_cancelled": true, "appointment_id": appt.id, "status": "cancelled"}`.
   - Se `appt.status == "completed"`, lançar `ToolException("Não é possível cancelar uma consulta já concluída.")`.
3. **Execução no modo `dry_run`:**
   - Se `ctx.dry_run` for `True`:
     - Retornar JSON simulado sem alterar a linha no banco:
       `{"dry_run": true, "appointment_id": appt.id, "would_status": "cancelled", "message": "[DRY-RUN] Consulta seria cancelada."}`.
4. **Cancelamento lógico (`draft` / `auto_send`):**
   - Chamar `cancelled = appointment_service.cancel_appointment(ctx.session, appt.id)`.
   - Se `reason` e `reason.strip()`:
     - Montar nota combinada preservando notas anteriores:
       `note_entry = f"[Cancelamento via e-mail]: {reason.strip()}"`
       `new_notes = f"{cancelled.notes}\n{note_entry}".strip() if cancelled.notes else note_entry`
     - Atualizar com `appointment_service.update_appointment(ctx.session, appt.id, AppointmentUpdate(notes=new_notes), ctx.settings)`.
5. **Retorno de sucesso:**
   - Retornar JSON com `appointment_id=cancelled.id`, `status="cancelled"`, `freed_start_time` (em fuso local) e `notes`.

---

## 5. Casos de Borda & Segurança
- **Idempotência:** chamar `cancel_appointment` duas vezes para o mesmo ID retorna sucesso controlado sem lançar exceção.
- **Liberação imediata do slot:** logo após o cancelamento, `check_availability` e `book_appointment` no mesmo horário passam a aceitar nova reserva.
- **Consulta de outro cliente:** bloqueada com `PromptInjectionToolError` no passo 1 com registro completo no logger `email_monitor.security` e em `security_events`.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_cancel_appointment_frees_slot_and_records_reason`: cancela, grava nota de motivo e confirma que o horário volta a ficar disponível em `check_availability` e aceita novo agendamento.
- `test_cancel_appointment_idempotent_and_rejects_completed`
- `test_cancel_appointment_dry_run_preserves_status`
- `test_cancel_appointment_blocks_foreign_client`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k cancel_appointment
```

### Rollback
Remover `CancelAppointmentInput` e `cancel_appointment` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
