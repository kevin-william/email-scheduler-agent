# TASK-03 — Tool `check_availability`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Permitir que o agente consulte no PostgreSQL os horários livres e ocupados de uma data específica, aplicando as regras de dias úteis (`WORK_DAYS`), horário comercial (`BUSINESS_HOURS_START`..`BUSINESS_HOURS_END`), duração (`APPOINTMENT_DURATION_MINUTES`) e fuso (`TIMEZONE`).

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`CheckAvailabilityInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `target_date` | `str` | Sim | `"Data desejada no formato YYYY-MM-DD (ex: 2026-12-21)."` |

### Contexto Oculto (`ToolContext`)
- `session: Session`
- `settings: Settings`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Parse da data:**
   - Executar `parsed_date = date.fromisoformat(target_date.strip())`.
   - Em `ValueError`, lançar `ToolException("Data inválida. Informe exatamente no formato YYYY-MM-DD, ex: 2026-12-21.")`.
2. **Bloqueio de data passada:**
   - Obter `today = datetime.now(ctx.settings.tz).date()`.
   - Se `parsed_date < today`, lançar `ToolException(f"A data {parsed_date.isoformat()} já passou. Informe uma data igual ou posterior a {today.isoformat()}.")`.
3. **Consulta ao serviço de agenda:**
   - Chamar `availability = appointment_service.get_availability(ctx.session, ctx.settings, parsed_date)`.
4. **Verificação de dia útil:**
   - Verificar `is_work_day = parsed_date.weekday() in ctx.settings.work_day_numbers`.
   - Se `not is_work_day`, retornar JSON informando `is_work_day=False`, `available_slots=[]` e mensagem `"Não há atendimento neste dia da semana."`.
5. **Formatação dos slots para o LLM:**
   - Montar lista `available` com objetos:
     - `start_time_iso`: `slot.start_time.isoformat()`
     - `label`: `f"{slot.start_time.strftime('%H:%M')} - {slot.end_time.strftime('%H:%M')}"`
   - Montar lista `booked` no mesmo formato resumido.
   - Retornar JSON com `date`, `timezone`, `slot_duration_minutes`, `is_work_day`, `available_slots` e `booked_count`.

---

## 5. Casos de Borda & Segurança
- **Formato `DD/MM/YYYY`:** rejeitado com `ToolException` educativa para o LLM corrigir na próxima iteração.
- **Consultas canceladas (`status == 'cancelled'`):** já são ignoradas por `get_availability`, então os respectivos horários aparecem como disponíveis.
- **Consultas com status `pending` (modo `draft`):** são consideradas ocupadas por `get_availability`, evitando ofertar o mesmo horário para dois clientes simultaneamente.
- **Modo `dry_run`:** somente leitura, executa normalmente.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_check_availability_workday_excludes_booked_and_keeps_cancelled_free`: horário ocupado (`scheduled`/`pending`) não aparece em `available_slots`, enquanto horário cancelado aparece livre.
- `test_check_availability_weekend_returns_not_work_day`: sábado/domingo retorna `is_work_day=False` e lista vazia.
- `test_check_availability_past_date_and_invalid_format_raise`: data anterior a hoje ou formato inválido lançam `ToolException`.

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k check_availability
```

### Rollback
Remover `CheckAvailabilityInput` e `check_availability` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
