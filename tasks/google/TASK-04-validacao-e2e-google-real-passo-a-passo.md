# Passo a passo — TASK-GOOGLE-04

[Especificação da validação E2E](./TASK-04-validacao-e2e-google-real.md)

1. **Ativar o ambiente virtual e instalar a nova dependência:**
   - Confirme que o PostgreSQL em container está ativo (`docker compose up -d`).
   - No `.venv`, instale o cliente Gmail editável e as dependências do projeto (incluindo `langchain-google-genai` adicionada na `TASK-GOOGLE-00`):
     ```bash
     source .venv/bin/activate
     pip install -e ./libs/gmail-client -e ".[dev]"
     ```
   - Verifique o import do conector (`python -c "import langchain_google_genai"`).

2. **Executar a suíte `pytest` em banco PostgreSQL descartável exclusivo e validar `git diff --check`:**
   - Em `tests/conftest.py`, o fixture `clean_tables` executa `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` no banco apontado por `TEST_DATABASE_URL` (com fallback para `DATABASE_URL` / `email_monitor`). Para preservar o banco operacional `email_monitor`, garanta que exista um banco descartável exclusivo (por exemplo, `email_monitor_test`) no PostgreSQL do container e defina `TEST_DATABASE_URL` explicitamente:
     ```bash
     TEST_DATABASE_URL="postgresql+psycopg://scheduler:scheduler_dev_pass@127.0.0.1:5432/email_monitor_test" \
       .venv/bin/pytest -v libs/gmail-client/tests tests
     ```
   - Em seguida, valide higiene de patches/arquivos com:
     ```bash
     git diff --check
     ```

3. **Ajustar o `.env` operacional (nunca expor segredos em logs ou Markdown):**
   - Revise o `.env` mantendo todos os valores secretos protegidos (não imprima nem registre os valores de `GOOGLE_API_KEY` ou `GMAIL_APP_PASSWORD`):
     - Defina `LLM_PROVIDER=google`.
     - Defina `GOOGLE_BASE_URL=https://generativelanguage.googleapis.com` (sem o sufixo `/v1beta/openai/`).
     - Confira se `GOOGLE_API_KEY` está preenchida com chave real (sem placeholder) e valide qual `GOOGLE_MODEL` existe no catálogo real `/v1beta/models` com suporte a `generateContent` (caso o modelo configurado não conste no catálogo, ajuste `GOOGLE_MODEL` para um modelo suportado retornado pela API).
     - Verifique se a porta configurada em `API_PORT` (padrão `8000`) está livre no host (`ss -tlnp` ou `lsof` na porta). Se a `8000` estiver ocupada por outro processo, escolha uma porta livre (ex.: `8001`) e atualize tanto `API_PORT` quanto `API_BASE_URL` (ex.: `http://127.0.0.1:8001`).
     - Confirme `GMAIL_ADDRESS` e uma Senha de App Google válida em `GMAIL_APP_PASSWORD`.
     - Mantenha `ACTION_MODE=draft` (lembrando que `draft` cria/atualiza registros na agenda via FastAPI e salva a resposta como rascunho no Gmail, sem enviar e-mail via SMTP).

4. **Executar os comandos reais na ordem obrigatória:**
   - Inicializar o schema e a extensão `btree_gist` no banco operacional (`DATABASE_URL`):
     ```bash
     .venv/bin/appointments-api db-init
     ```
   - Subir o servidor FastAPI em um terminal dedicado (ou processo em background monitorado) usando a porta livre configurada e confirmar `GET /health` retornando `{"status": "ok"}`:
     ```bash
     .venv/bin/appointments-api serve
     ```
   - Validar o catálogo nativo Google, a presença de `GOOGLE_MODEL` e a invocação da tool `ping` (verificando ausência de vazamento de `GOOGLE_API_KEY` em mensagens):
     ```bash
     .venv/bin/appointments-api check-llm
     ```
   - Executar o *preflight* completo (PostgreSQL + FastAPI `/health` + Google GenAI + Gmail IMAP/SMTP):
     ```bash
     .venv/bin/appointments-api preflight
     ```
   - Executar um lote real limitado a 5 e-mails em `ACTION_MODE=draft`, conferindo os desfechos impressos no terminal, rascunhos/pastas no Gmail e registros no banco operacional:
     ```bash
     .venv/bin/appointments-api run-once --limit 5
     ```
   - Iniciar o monitor contínuo e testar o encerramento gracioso enviando `SIGINT` (`Ctrl+C`) ou `SIGTERM`, confirmando conclusão do ciclo em andamento e saída limpa (`Watch encerrado com segurança.`, código `0`):
     ```bash
     .venv/bin/appointments-api watch --interval 30
     ```

5. **Atualizar o status das tarefas ao concluir:**
   - Após confirmar todos os passos acima com sucesso, atualize o status em [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md) e nos arquivos de `tasks/google/` (`TASK-00` a `TASK-04`) registrando o resultado das validações executadas (sem incluir valores de segredos ou dados sensíveis de caixa real).
