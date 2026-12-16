# TASK-03 — Tool `check_availability` (via API HTTP)

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Consultar na API FastAPI (`GET /appointments/availability?date=YYYY-MM-DD`) os horários disponíveis e ocupados de uma data específica.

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
- `api_client: httpx.Client`
- `timezone: str`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Parse da data:**
   - `parsed_date = date.fromisoformat(target_date.strip())`; em `ValueError`, lançar `ToolException("Data inválida. Informe exatamente no formato YYYY-MM-DD, ex: 2026-12-21.")`.
2. **Bloqueio de data passada:**
   - `today = datetime.now(ctx.tz).date()`.
   - Se `parsed_date < today`, lançar `ToolException(f"A data {parsed_date.isoformat()} já passou. Informe uma data igual ou posterior a {today.isoformat()}.")`.
3. **Consulta na API FastAPI:**
   - `resp = _api_request(ctx, "GET", "/appointments/availability", params={"date": parsed_date.isoformat()})`.
   - Se `resp.status_code != 200`, lançar `ToolException(f"Erro ao consultar disponibilidade na API: {_extract_error_detail(resp)}")`.
   - Ler `data = resp.json()`.
4. **Formatação dos slots para o LLM:**
   - Para cada slot em `data["available_slots"]`, formatar `start_time_iso` e `label` (`HH:MM - HH:MM`).
   - Se `available_slots` estiver vazio e `booked_slots` estiver vazio, indicar que pode ser dia sem expediente (`"Nenhum horário disponível nesta data (sem expediente ou agenda fechada)."`).
   - Retornar JSON com `date`, `timezone`, `slot_duration_minutes`, `available_slots` e `booked_count`.

---

## 5. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_check_availability_calls_api_and_excludes_booked_slots`
- `test_check_availability_weekend_returns_empty_available_slots`
- `test_check_availability_past_date_and_invalid_format_raise`

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k check_availability
```

### Rollback
Remover `CheckAvailabilityInput` e `build_check_availability_tool` de `src/email_monitor/agent/tools.py` e os testes correspondentes.
