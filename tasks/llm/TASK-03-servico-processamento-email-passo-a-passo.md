# Passo a passo — TASK-LLM-03

[Especificação do monitor](./TASK-03-servico-processamento-email.md)

1. Em `schemas.py`, defina os contratos de claim e atualização. Reuse a tabela `ProcessedEmail`, a unicidade de `message_id` e os campos existentes de intenção, ID da consulta, resposta e erro. Crie `services/processed_emails.py` e as rotas `POST /processed-emails/claim` e `PATCH /processed-emails/{id}`. Responda `409` somente na colisão da chave única. Permita que o monitor acrescente um erro de organização sem substituir um status de entrega confirmado.
2. Em `config.py` e `.env.example`, proponha `ACTION_MODE=dry_run` como padrão inicial. Reuse a configuração da clínica e adicione `MARK_AS_SEEN` (padrão falso), `MAX_EMAILS_PER_POLL` (10) e `POLL_INTERVAL_SECONDS` (30). Para o MVP, mantenha os quatro nomes de pastas da especificação em `monitor.py`.
3. Crie `EmailMonitorPipeline` em `monitor.py`. Receba configurações, cliente HTTP, modelo e Gmail quando necessário. `run_once` lê um lote de não lidos com `fetch_unread_emails`. `process_single_email` recebe o e-mail, monta `ToolContext` e delega ao grafo. Em `dry_run`, devolva relatório com o desfecho e a resposta proposta sem chamar claim nem métodos de escrita do Gmail. A CLI pode passar um e-mail sintético diretamente a esse caminho.
4. Em modo real, tente o claim antes de chamar o grafo. Em `409`, devolva um relatório de duplicidade e encerre o item. Registre intenção, ID confirmado e resposta proposta na linha do claim antes de escrever no Gmail. Se esse registro falhar, interrompa o despacho; o claim existente evita que outro poll repita a operação.
5. Despache o desfecho do grafo conforme a tabela. Ao criar rascunho ou enviar, use o remetente como destinatário, o assunto original e os campos de thread da mensagem (`message_id` e `references`). Deixe a biblioteca Gmail montar a resposta. Trate um retorno `simulated` em modo real como inconsistência e encaminhe para revisão.

   | Resultado do grafo | Registro e destino |
   | --- | --- |
   | `skipped` | Registre `skipped` e mova para `Consultas/Ignorados`. |
   | `security_blocked` | Registre `security_blocked` e mova para `Consultas/Quarentena`. |
   | `review_required` | Registre `review_required` e mantenha na origem. |
   | `appointment_changed` ou `reply_only` em `draft` | Salve o rascunho, registre `drafted` e mova para `Consultas/Pendentes`. |
   | `appointment_changed` ou `reply_only` em `auto_send` | Envie, registre `sent` e mova para `Consultas/Processados`. |

6. Registre o sucesso da entrega antes de organizar o Gmail. Com `MARK_AS_SEEN` ativo, chame `mark_as_seen(mail.uid, mailbox=mail.mailbox)` e depois `move_email(mail.uid, destino, source_mailbox=mail.mailbox, create_destination=True)`. Falha de marcação ou movimento vai para o relatório e para `error_message`, mantendo o status confirmado. Se o SMTP ou o APPEND tiver resultado incerto, registre `review_required`. Se o PATCH falhar depois de o Gmail aceitar a entrega, informe o ocorrido no relatório e mantenha o claim para revisão manual. Em recuperação, confira a agenda, os enviados ou rascunhos e a mensagem original antes de decidir se pode retomar. Uma falha de organização depois de entrega confirmada pede apenas correção da organização.
7. Em `tests/test_monitor_pipeline.py`, exercite os casos de aceite com mocks. Inclua falha do PATCH após a entrega e confirmação de que o envio não se repete. Para o teste de claims concorrentes, use um banco descartável indicado explicitamente por `TEST_DATABASE_URL`. A fixture atual executa `TRUNCATE`, inclusive quando acionada a partir de um teste aparentemente unitário.
