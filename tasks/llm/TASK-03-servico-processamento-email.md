# TASK-LLM-03 — Monitor Gmail e registro de processamento

- **Status:** Concluída e validada (mocks de Gmail/LLM e concorrência/PATCH contra PostgreSQL descartável em `tests/test_monitor_pipeline.py`).
- **Pré-requisito:** [TASK-LLM-02](./TASK-02-grafo-langgraph-agendamento.md)
- **Índice:** [TASKS_LLM.md](../../TASKS_LLM.md)
- **Implementação:** [Passo a passo](./TASK-03-servico-processamento-email-passo-a-passo.md)

## Objetivo

Ler e-mails com `GmailClient`, consumir `AgentOutcome` e controlar a entrega e a organização no Gmail. O monitor acessa `processed_emails` pela FastAPI. O padrão proposto na configuração é `dry_run`, inclusive no `.env.example`.

## Fluxo

- **Simulação:** `dry_run` ignora o claim de execução real, consulta a API e imprime o que faria. Com e-mail real, o monitor lê via IMAP sem marcar como lido. Não grava em `processed_emails`, não altera a agenda e não escreve no Gmail. A auditoria de segurança das tools continua ativa.
- **Execução real:** `POST /processed-emails/claim` insere `processing` com chave única por `message_id`. Em `409`, nenhuma etapa com efeito externo é repetida. Um claim pendente ou falho exige conferência antes de liberar novo processamento. Use `PATCH /processed-emails/{id}` para registrar desfechos. O endpoint de listagem fica fora do MVP.
- **Despacho:** salve rascunhos em `draft` e envie em `auto_send`. Registre `drafted` ou `sent` imediatamente após o retorno de sucesso, antes de marcar ou mover o e-mail. Falha de organização preserva o status da entrega. Uma entrega de resultado incerto exige revisão sem reenvio automático.
- **Pastas:** use `Consultas/Pendentes` para rascunhos, `Consultas/Processados` para respostas enviadas, `Consultas/Ignorados` para e-mails irrelevantes e `Consultas/Quarentena` para bloqueios. Casos de revisão ficam na pasta original. Se `MARK_AS_SEEN` estiver ativo, marque na origem antes do `MOVE`.

## Aceite

Verificar que `dry_run` permite executar o mesmo e-mail depois em modo real, dois claims concorrentes produzem um vencedor e falha após SMTP aceito preserva `sent`. Cobrir rascunho, pasta de mensagens processadas, quarentena sem resposta, revisão sem reenvio e ordem de marcação e movimento. Use fakes para Gmail e LLM e um banco descartável explícito para o teste de concorrência da API.
