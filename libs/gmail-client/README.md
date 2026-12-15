# gmail-client

Biblioteca Python independente (sem dependência de Web API) para operar contas Gmail via **IMAP** e **SMTP** com Senha de App.

## Recursos
- **Leitura por UID** (`BODY.PEEK[]`) sem marcar mensagens como lidas automaticamente.
- **Resposta com threading RFC 5322** (`In-Reply-To`, `References`, prefixo `Re:`).
- **Rascunho no Gmail** (`IMAP APPEND` com flag `\Draft` e detecção automática da pasta `\Drafts`).
- **Gerenciamento de pastas/labels** (`list_folders`, `create_folder`, `ensure_folder`).
- **Movimentação de e-mails** (`UID MOVE` com fallback `UID COPY` + `\Deleted` + `EXPUNGE`).

## Uso rápido

```python
from gmail_client import GmailClient, GmailConfig

config = GmailConfig.from_env()
client = GmailClient(config)

emails = client.fetch_unread_emails(limit=5)
client.ensure_folder("Consultas/Processados")
for mail in emails:
    print(mail.uid, mail.sender_email, mail.subject)
    client.move_email(mail.uid, "Consultas/Processados", source_mailbox="INBOX")
```
