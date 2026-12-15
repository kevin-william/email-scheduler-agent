# TASK-04 — Tool `list_my_appointments`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Listar as consultas associadas exclusivamente ao cliente remetente (`ctx.sender_email`) na tabela `client_appointments`, permitindo ao agente descobrir o `appointment_id` correto antes de reagendar, cancelar ou responder perguntas sobre agendamentos existentes.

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
- `session: Session`
- `settings: Settings`
- `sender_email: str`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Localizar cliente do remetente:**
   - Chamar `client = client_service.get_client_by_email(ctx.session, ctx.sender_email)`.
   - Se `client is None`, retornar JSON:
     ```json
     {
       "client_found": false,
       "appointments": [],
       "message": "Remetente ainda não possui cadastro nem consultas registradas."
     }
     ```
2. **Consultar agendamentos vinculados:**
   - Chamar `rows = appointment_service.list_appointments(ctx.session, client_id=client.id, limit=50)`.
3. **Filtrar status:**
   - Se `not include_cancelled`, filtrar `[row for row in rows if row.status != "cancelled"]`.
4. **Converter horários e serializar:**
   - Para cada consulta, converter `start_time` e `end_time` para `ctx.settings.tz` (`_to_clinic_tz`) e montar item:
     - `appointment_id`: `row.id`
     - `title`: `row.title`
     - `reason`: `row.reason`
     - `start_time`: `local_start.isoformat()`
     - `end_time`: `local_end.isoformat()`
     - `status`: `row.status`
   - Retornar JSON com `client_id=client.id`, `count=len(items)` e `appointments=items`.

---

## 5. Casos de Borda & Segurança
- **Isolamento estrito:** o `client_id` consultado é sempre derivado de `ctx.sender_email`, impedindo qualquer leitura de consultas de outros clientes.
- **Consulta com múltiplos clientes em `client_appointments`:** se o remetente for `companion` ou `participant`, a consulta aparece normalmente na sua listagem.
- **Remetente sem cadastro prévio:** retorna lista vazia sem lançar exceção.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_list_my_appointments_isolates_sender`: cria consultas para dois clientes e valida que o remetente só vê as suas.
- `test_list_my_appointments_filters_cancelled_by_default`: oculta `cancelled` quando `include_cancelled=False` e exibe quando `include_cancelled=True`.
- `test_list_my_appointments_unknown_sender_returns_empty`: retorna `client_found=False` e `appointments=[]`.

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k list_my_appointments
```

### Rollback
Remover `ListMyAppointmentsInput` e `list_my_appointments` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
