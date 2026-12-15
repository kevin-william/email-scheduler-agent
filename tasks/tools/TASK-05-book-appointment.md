# TASK-05 — Tool `book_appointment`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-01-find-client-by-email.md](./TASK-01-find-client-by-email.md), [TASK-02-register-client.md](./TASK-02-register-client.md), [TASK-03-check-availability.md](./TASK-03-check-availability.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Agendar uma nova consulta no PostgreSQL associando o cliente remetente na tabela `client_appointments`, garantindo horário comercial, ausência de sobreposição via `ExcludeConstraint` GiST e comportamento correto por `ACTION_MODE` (`dry_run`, `draft`, `auto_send`).

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`BookAppointmentInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `client_id` | `int` | Sim (`gt=0`) | `"ID do cliente obtido via find_client_by_email ou register_client."` |
| `title` | `str` | Sim (`min_length=1`, `max_length=200`) | `"Título curto da consulta, ex: Consulta Inicial."` |
| `start_time_iso` | `str` | Sim | `"Data e hora de início em ISO-8601 com fuso, ex: 2026-12-21T14:00:00-03:00."` |
| `duration_minutes` | `int \| None` | Não (`ge=10`, `le=240`) | `"Duração opcional em minutos. Omitir para usar o padrão da clínica."` |
| `reason` | `str \| None` | Não | `"Motivo ou observação informada pelo cliente no e-mail."` |

### Contexto Oculto (`ToolContext`)
- `session: Session`
- `settings: Settings`
- `sender_email: str`
- `source_message_id: str`
- `action_mode: Literal["dry_run", "draft", "auto_send"]`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação estrita de ownership:**
   - Obter `sender_client = _require_sender_client(ctx)`.
   - Se `client_id != sender_client.id`:
     - Registrar incidente via `record_prompt_injection(ctx, rule_triggered="foreign_client_id_booking", tool_name="book_appointment", tool_arguments={"client_id": client_id, "title": title, "start_time_iso": start_time_iso, "duration_minutes": duration_minutes, "reason": reason}, attempted_target=f"client_id={client_id}", severity="HIGH")`.
     - Lançar `PromptInjectionToolError("Acesso negado: o client_id informado não pertence ao remetente do e-mail.")`.
2. **Parse e validação temporal:**
   - Converter `start_dt = _parse_iso_datetime(start_time_iso, ctx.settings)`.
   - Se `start_dt <= datetime.now(ctx.settings.tz)`, lançar `ToolException("Não é possível agendar uma consulta no passado.")`.
   - Calcular `minutes = duration_minutes or ctx.settings.appointment_duration_minutes` e `end_dt = start_dt + timedelta(minutes=minutes)`.
3. **Execução no modo `dry_run`:**
   - Se `ctx.dry_run` for `True`:
     - Validar regras de expediente com `appointment_service.validate_business_hours(start_dt, end_dt, ctx.settings)` (capturando `DomainValidationError` -> `ToolException`).
     - Verificar sobreposição no banco (`Appointment.status != "cancelled"`, `Appointment.end_time > utc_start`, `Appointment.start_time < utc_end`).
     - Se houver conflito, obter `hint = _format_availability_hint(ctx, start_dt)` e lançar `ToolException(f"Horário indisponível (conflito de agenda). Horários livres neste dia: {hint}")`.
     - Retornar JSON simulado **sem commitar** em `appointments` ou `client_appointments`:
       ```json
       {
         "dry_run": true,
         "would_status": "pending",
         "client_id": 1,
         "start_time": "2026-12-21T14:00:00-03:00",
         "end_time": "2026-12-21T14:30:00-03:00",
         "message": "[DRY-RUN] Horário válido e livre; consulta não gravada no banco."
       }
       ```
4. **Definição de status e persistência (`draft` / `auto_send`):**
   - `target_status = "pending" if ctx.action_mode == "draft" else "scheduled"`.
   - Construir `AppointmentCreate(title=title, reason=reason, start_time=start_dt, end_time=end_dt, status=target_status, source_message_id=ctx.source_message_id or None, client_ids=[sender_client.id])`.
   - Chamar `created = appointment_service.create_appointment(ctx.session, payload, ctx.settings)`.
5. **Mapeamento de exceções para `ToolException`:**
   - `DomainValidationError` -> `raise ToolException(str(exc))`
   - `NotFoundError` -> `raise ToolException(str(exc))`
   - `ConflictError` -> calcular `hint = _format_availability_hint(ctx, start_dt)` e `raise ToolException(f"Horário indisponível (conflito de agenda). Horários livres neste dia: {hint}")`.
6. **Retorno de sucesso:**
   - Retornar JSON com `appointment_id=created.id`, `status=created.status`, `title=created.title`, `start_time`, `end_time` (no fuso local `ctx.settings.tz`) e `client_id=sender_client.id`.

---

## 5. Casos de Borda & Segurança
- **Double-booking / colisão parcial:** se já existir consulta `14:00-14:30` e o cliente pedir `14:15`, o `ExcludeConstraint` GiST rejeita e o agente recebe os slots livres do dia para sugerir alternativas.
- **Intervalo contíguo (`[14:30, 15:00)` após `[14:00, 14:30)`):** aceito normalmente por conta do intervalo semi-aberto `[)`.
- **Prompt injection de `client_id`:** bloqueado no passo 1 se o LLM tentar passar o ID de outro cliente, gravando o incidente completo no logger `email_monitor.security` e na tabela `security_events` antes de lançar `PromptInjectionToolError`.
- **Horário em `dry_run` com `client_id=0` (simulado na `register_client`):** se `ctx.dry_run` e `sender_client` não existir ainda no banco, decidir no contexto se `dry_run` pode validar mesmo com `register_client` simulado (ou testar com cliente existente + caso simulado documentado: se `ctx.dry_run` e `get_client_by_email` retornar `None` e `client_id == 0`, validar horário/conflitos mesmo assim sem falhar!). *Detalhe importante de ponta a ponta:* tratar `if ctx.dry_run and sender_client is None and client_id == 0:` para o fluxo completo `register_client` -> `book_appointment` funcionar em `dry_run` sem tocar no banco!

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_book_appointment_draft_creates_pending_and_links_client`
- `test_book_appointment_auto_send_creates_scheduled`
- `test_book_appointment_conflict_raises_tool_exception_with_free_slots`
- `test_book_appointment_dry_run_validates_conflict_and_allows_simulated_client_id_zero`
- `test_book_appointment_blocks_mismatched_client_id_and_logs_prompt_injection`
- `test_book_appointment_rejects_past_and_outside_business_hours`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k book_appointment
```

### Rollback
Remover `BookAppointmentInput` e `book_appointment` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
