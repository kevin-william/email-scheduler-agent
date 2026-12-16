# Índice de Tarefas — Tools do Agente LangChain (`exercicio-01-email-monitor`)

> **Arquitetura:** Todas as tools do agente consomem exclusivamente a **API FastAPI via HTTP (`httpx.Client`)**, sem acesso direto ao PostgreSQL.  
> **Plano arquitetural:** [PLAN_TOOLS.md](./PLAN_TOOLS.md)

| ID | Escopo | Dependências | Arquivo da Tarefa |
|---|---|---|---|
| **TASK-00** | Fundação API-first: `httpx` + `GET /clients?email=` + `POST /security-events` + `ToolContext(api_client)` | Fase A concluída | [TASK-00-fundacao.md](./tasks/tools/TASK-00-fundacao.md) |
| **TASK-01** | Tool `find_client_by_email` (`GET /clients?email=...`) | TASK-00 | [TASK-01-find-client-by-email.md](./tasks/tools/TASK-01-find-client-by-email.md) |
| **TASK-02** | Tool `register_client` (`POST /clients`) | TASK-00, TASK-01 | [TASK-02-register-client.md](./tasks/tools/TASK-02-register-client.md) |
| **TASK-03** | Tool `list_available_appointment_slots` (`GET /appointments/availability`) | TASK-00 | [TASK-03-list-available-appointment-slots.md](./tasks/tools/TASK-03-list-available-appointment-slots.md) |
| **TASK-04** | Tool `list_my_appointments` (`GET /appointments?client_id=...`) | TASK-00, TASK-01 | [TASK-04-list-my-appointments.md](./tasks/tools/TASK-04-list-my-appointments.md) |
| **TASK-05** | Tool `book_appointment` (`POST /appointments`) | TASK-00 .. TASK-03 | [TASK-05-book-appointment.md](./tasks/tools/TASK-05-book-appointment.md) |
| **TASK-06** | Tool `reschedule_appointment` (`PATCH /appointments/{id}`) | TASK-00, TASK-04 | [TASK-06-reschedule-appointment.md](./tasks/tools/TASK-06-reschedule-appointment.md) |
| **TASK-07** | Tool `cancel_appointment` (`DELETE /appointments/{id}`) | TASK-00, TASK-04 | [TASK-07-cancel-appointment.md](./tasks/tools/TASK-07-cancel-appointment.md) |
| **TASK-08** | Fábrica `build_scheduling_tools`, validação `bind_tools` e suíte integrada | TASK-01 .. TASK-07 | [TASK-08-fabrica-e-suite-integrada.md](./tasks/tools/TASK-08-fabrica-e-suite-integrada.md) |
