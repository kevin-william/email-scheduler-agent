# TASK-02 — Tool `register_client`

- **Status:** Pendente
- **Pré-requisitos:** [TASK-00-fundacao.md](./TASK-00-fundacao.md), [TASK-01-find-client-by-email.md](./TASK-01-find-client-by-email.md)
- **Plano de referência:** [PLAN_TOOLS.md](../../PLAN_TOOLS.md)

---

## 1. Objetivo
Permitir que o agente cadastre o remetente na tabela `clients` quando ele ainda não existir no PostgreSQL, obtendo um `client_id` válido (requisito estrito de `create_appointment`).

---

## 2. Arquivos Alvo
- **Alterar:** `src/email_monitor/agent/tools.py`
- **Alterar:** `tests/test_agent_tools.py`

---

## 3. Contrato da Tool

### Schema Visível ao LLM (`RegisterClientInput(BaseModel)`)
| Campo | Tipo | Obrigatório | Descrição para o LLM |
|---|---|---|---|
| `name` | `str` | Sim (`min_length=1`, `max_length=150`) | `"Nome completo do cliente."` |
| `phone` | `str \| None` | Não (`max_length=40`) | `"Telefone ou WhatsApp se informado no e-mail."` |
| `notes` | `str \| None` | Não | `"Observações relevantes informadas pelo cliente."` |

### Contexto Oculto (`ToolContext`)
- `session: Session`
- `sender_email: str` *(o campo `email` nunca é aceito do LLM; é sempre fixado em `ctx.sender_email`)*
- `sender_name: str`
- `action_mode: Literal["dry_run", "draft", "auto_send"]`

---

## 4. Fluxo de Execução Passo a Passo (Ponta a Ponta)
1. **Checagem idempotente inicial:**
   - Chamar `existing = client_service.get_client_by_email(ctx.session, ctx.sender_email)`.
   - Se `existing is not None`, retornar JSON:
     ```json
     {
       "created": false,
       "already_existed": true,
       "client_id": 1,
       "name": "Maria Silva",
       "email": "maria@example.com"
     }
     ```
2. **Normalização e validação do nome:**
   - Calcular `clean_name = name.strip() or ctx.sender_name.strip()`.
   - Se `clean_name` continuar vazio, lançar `ToolException("Não foi possível cadastrar o cliente sem um nome válido.")`.
3. **Tratamento de `dry_run`:**
   - Se `ctx.dry_run` for `True`:
     - **Não** chamar `create_client` e **não** gravar no banco.
     - Retornar JSON simulado:
       ```json
       {
         "dry_run": true,
         "created": false,
         "client_id": 0,
         "name": "Maria Silva",
         "email": "maria@example.com",
         "message": "[DRY-RUN] Cliente validado; cadastro não gravado no banco."
       }
       ```
4. **Persistência no PostgreSQL (`draft` ou `auto_send`):**
   - Instanciar `ClientCreate(name=clean_name, email=ctx.sender_email, phone=phone, notes=notes)`.
   - Chamar `client = client_service.create_client(ctx.session, payload)`.
   - Se ocorrer `ConflictError` por corrida, buscar novamente com `get_client_by_email` e retornar como `already_existed=True`; se continuar `None`, lançar `ToolException(str(exc))`.
5. **Retorno de sucesso:**
   - Retornar JSON com `created=True`, `client_id=client.id`, `name=client.name`, `email=client.email`.

---

## 5. Casos de Borda & Segurança
- **E-mail forjado no corpo da mensagem:** o agente não tem argumento `email` no schema, garantindo que nunca crie cadastro em nome de outro endereço.
- **Nome apenas com espaços (`"   "`):** usa fallback `ctx.sender_name` ou lança `ToolException`.
- **Reexecução:** se o LLM chamar `register_client` sem ter chamado `find_client_by_email` antes e o cliente já existir, retorna o `client_id` existente sem quebrar o fluxo.

---

## 6. Critérios de Aceite & Testes (`tests/test_agent_tools.py`)
- `test_register_client_creates_in_postgres`: persiste novo registro na tabela `clients` com `ctx.sender_email` e retorna `client_id`.
- `test_register_client_is_idempotent_when_client_exists`: retorna `already_existed=True` e o mesmo `client_id` sem duplicar linha.
- `test_register_client_dry_run_does_not_persist`: retorna `dry_run=True` e mantém contagem de `clients` em `0`.
- `test_register_client_empty_name_without_sender_name_raises`: lança `ToolException`.

### Validação
```bash
.venv/bin/pytest -v tests/test_agent_tools.py -k register_client
```

### Rollback
Remover `RegisterClientInput` e `register_client` de `src/email_monitor/agent/tools.py` e os testes correspondentes em `tests/test_agent_tools.py`.
