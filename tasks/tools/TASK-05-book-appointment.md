# TASK-05 — Tool `book_appointment` (via API HTTP)

- **Status:** Concluída
- **Pré-requisitos:** [TASK-00](./TASK-00-fundacao.md) .. [TASK-03](./TASK-03-list-available-appointment-slots.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Agendar uma nova consulta através da **API FastAPI** (`POST /appointments`) associando o cliente remetente, traduzindo conflitos (`409 Conflict`) e validações (`422`) da API em `ToolException` enriquecida com sugestões livres, e respeitando `ACTION_MODE` (`dry_run`, `draft`, `auto_send`).

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`BookAppointmentInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `client_id` | `int` | Sim (`ge=0`) | `"ID do cliente obtido via find_client_by_email ou register_client (0 permitido apenas em simulação dry_run)."` |
| `title` | `str` | Sim (`min_length=1`, `max_length=200`) | `"Título curto da consulta, ex: Consulta Inicial."` |
| `start_time_iso` | `str` | Sim | `"Data e hora de início em ISO-8601 com fuso, ex: 2026-12-21T14:00:00-03:00."` |
| `duration_minutes` | `int \| None` | Não (`ge=10`, `le=240`) | `"Duração opcional em minutos. Omitir para usar o padrão."` |
| `reason` | `str \| None` | Não | `"Motivo ou observação informada pelo cliente."` |

### Contexto Oculto (`ToolContext`)
- `api_client: httpx.Client`, `sender_email`, `source_message_id`, `timezone`, `default_duration_minutes`, `action_mode`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Validação estrita de ownership via API:**
   - Buscar `sender_client = _fetch_sender_client(ctx)` (`GET /clients?email=...`).
   - Se `ctx.dry_run` e `sender_client is None` e `client_id == 0`: permitir continuar para validação simulada (fluxo `register_client` simulado -> `book_appointment` simulado).
   - Caso contrário: se `sender_client is None`, lançar `ToolException("Remetente ainda não possui cadastro. Utilize register_client antes.")`.
   - Se `client_id != sender_client["id"]`:
     - Chamar `record_prompt_injection(ctx, rule_triggered="foreign_client_id_booking", tool_name="book_appointment", tool_arguments={...}, attempted_target=f"client_id={client_id}", severity="HIGH")`.
     - Lançar `PromptInjectionToolError("Acesso negado: o client_id informado não pertence ao remetente do e-mail.")`.
2. **Parse e checagem temporal:**
   - `start_dt = _parse_iso_datetime(start_time_iso, ctx.tz)`.
   - Se `start_dt <= datetime.now(ctx.tz)`, lançar `ToolException("Não é possível agendar uma consulta no passado.")`.
   - `minutes = duration_minutes or ctx.default_duration_minutes`, `end_dt = start_dt + timedelta(minutes=minutes)`.
3. **Execução no modo `dry_run`:**
   - Consultar `GET /appointments/availability?date=YYYY-MM-DD`.
   - Verificar se `booked_slots` colide com `[start_dt, end_dt)` (e se há expediente para o dia conforme `available_slots` + `booked_slots`): se colidir, lançar `ToolException` com `_format_availability_hint(ctx, start_dt)`.
   - Retornar JSON simulado **sem** chamar `POST /appointments`.
4. **Persistência via API (`draft` / `auto_send`):**
   - `target_status = "pending" if ctx.action_mode == "draft" else "scheduled"`.
   - Chamar `POST /appointments` com `title`, `reason`, `start_time`, `end_time`, `status=target_status`, `source_message_id`, `client_ids=[sender_client["id"]]`.
   - Mapeamento de status HTTP:
     - `409`: buscar `_format_availability_hint(ctx, start_dt)` e lançar `ToolException(f"Horário indisponível (conflito de agenda). Horários livres neste dia: {hint}")`.
     - `422` / `404` / outros `>= 400`: lançar `ToolException(_extract_error_detail(resp))`.
5. **Retorno de sucesso (`201 Created`):**
   - Retornar JSON com `appointment_id`, `status`, `title`, `start_time`, `end_time` e `client_id`.

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_book_appointment_draft_posts_pending_via_api`
- `test_book_appointment_auto_send_posts_scheduled_via_api`
- `test_book_appointment_409_conflict_returns_free_slots_in_tool_exception`
- `test_book_appointment_dry_run_checks_availability_without_post`
- `test_book_appointment_blocks_mismatched_client_id_and_logs_prompt_injection`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k book_appointment
```

### Rollback
Remover `BookAppointmentInput` e `build_book_appointment_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
