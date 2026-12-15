# Índice de Tarefas — Tools do Agente LangChain (`exercicio-01-email-monitor`)

> **Modo:** Planejamento (cada tarefa possui seu próprio arquivo `.md` detalhado ponta a ponta em `tasks/tools/`).  
> **Plano arquitetural:** [PLAN_TOOLS.md](./PLAN_TOOLS.md)

| ID | Escopo | Dependências | Arquivo da Tarefa |
|---|---|---|---|
| **TASK-00** | Fundação: dependências LangChain, `get_client_by_email`, `ToolContext` e helpers | Fase A concluída | [TASK-00-fundacao.md](./tasks/tools/TASK-00-fundacao.md) |
| **TASK-01** | Tool `find_client_by_email` | TASK-00 | [TASK-01-find-client-by-email.md](./tasks/tools/TASK-01-find-client-by-email.md) |
| **TASK-02** | Tool `register_client` | TASK-00, TASK-01 | [TASK-02-register-client.md](./tasks/tools/TASK-02-register-client.md) |
| **TASK-03** | Tool `check_availability` | TASK-00 | [TASK-03-check-availability.md](./tasks/tools/TASK-03-check-availability.md) |
| **TASK-04** | Tool `list_my_appointments` | TASK-00 | [TASK-04-list-my-appointments.md](./tasks/tools/TASK-04-list-my-appointments.md) |
| **TASK-05** | Tool `book_appointment` | TASK-00, TASK-01, TASK-02, TASK-03 | [TASK-05-book-appointment.md](./tasks/tools/TASK-05-book-appointment.md) |
| **TASK-06** | Tool `reschedule_appointment` | TASK-00, TASK-04 | [TASK-06-reschedule-appointment.md](./tasks/tools/TASK-06-reschedule-appointment.md) |
| **TASK-07** | Tool `cancel_appointment` | TASK-00, TASK-04 | [TASK-07-cancel-appointment.md](./tasks/tools/TASK-07-cancel-appointment.md) |
| **TASK-08** | Fábrica `build_scheduling_tools`, validação `bind_tools` e suíte integrada | TASK-01 .. TASK-07 | [TASK-08-fabrica-e-suite-integrada.md](./tasks/tools/TASK-08-fabrica-e-suite-integrada.md) |
