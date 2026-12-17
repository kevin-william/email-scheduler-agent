# Complemento Passo a Passo Literal — `TASK-LLM-04` (CLI e Smoke Test OpenCode Go)

> **Uso deste arquivo:** guia literal, passo a passo, para implementar a [TASK-04-cli-monitor-e-smoke-opencode-go.md](./TASK-04-cli-monitor-e-smoke-opencode-go.md).

---

## Passo 1 — Criar os handlers dos novos subcomandos em `src/email_monitor/cli.py`
1. Abra `src/email_monitor/cli.py`.
2. Adicione os imports necessários:
   - Biblioteca padrão: `signal`, `time`, `datetime`, `timezone` (de `datetime`), `Literal`.
   - `httpx`.
   - `GmailClient`, `GmailConfig` (`gmail_client`) e `EmailMessageData` (`gmail_client.models`).
   - `build_chat_model`, `fetch_opencode_models` (`email_monitor.agent`).
   - `EmailMonitorPipeline` (`email_monitor.monitor`).
   - `Settings` (`email_monitor.config`).
3. Crie as 4 funções auxiliares testáveis diretamente sem `sys.argv`:
   1. **`run_check_llm(settings: Settings) -> int`:**
      - Chame `models = fetch_opencode_models(settings)` e imprima os modelos retornados (destacando se `settings.opencode_model` está na lista).
      - Instancie `llm = build_chat_model(settings)` e teste `llm.invoke("Responda apenas OK.")`.
      - Teste `llm.bind_tools(...)` usando um `ToolContext` apontando para `httpx.Client(base_url=settings.api_base_url)` + `build_scheduling_tools(ctx)` confirmando que a vinculação ocorre sem erro.
      - Retorne `0` em sucesso.
   2. **`run_simulate(settings: Settings, *, sender_email: str, sender_name: str, subject: str, body: str, mode: Literal["dry_run", "draft", "auto_send"] = "dry_run") -> int`:**
      - Crie uma cópia das configurações com `action_mode = mode` (`settings.model_copy(update={"action_mode": mode})`).
      - Construa um `EmailMessageData(uid="sim-1", mailbox="INBOX", message_id=f"<sim-{int(time.time())}@local.test>", sender_name=sender_name, sender_email=sender_email, subject=subject, body_text=body, date=datetime.now(timezone.utc))`.
      - Instancie `llm = build_chat_model(sim_settings)`, um `GmailClient` (que em `dry_run` não toca no Gmail) e `httpx.Client(base_url=sim_settings.api_base_url, timeout=sim_settings.api_timeout_seconds)`.
      - Execute `EmailMonitorPipeline(...).process_single_email(mail)` e imprima o `EmailProcessReport` resultante em JSON legível.
   3. **`build_runtime_pipeline(settings: Settings) -> tuple[EmailMonitorPipeline, httpx.Client]`:**
      - Crie `gmail_config = GmailConfig(email_address=settings.gmail_address, app_password=settings.gmail_app_password, imap_host=settings.imap_host, imap_port=settings.imap_port, smtp_host=settings.smtp_host, smtp_port=settings.smtp_port, smtp_use_ssl=settings.smtp_use_ssl, default_mailbox=settings.imap_mailbox)`.
      - Crie `gmail_config.require_credentials()`.
      - Crie `api_client = httpx.Client(base_url=settings.api_base_url, timeout=settings.api_timeout_seconds)`.
      - Retorne `(EmailMonitorPipeline(settings=settings, gmail_client=GmailClient(gmail_config), api_client=api_client, llm=build_chat_model(settings)), api_client)`.
   4. **`run_watch_loop(settings: Settings, *, interval_seconds: int | None = None, max_cycles: int | None = None) -> int`:**
      - Configure flag `stop_requested = False` com `signal.signal(signal.SIGINT, ...)` e `signal.signal(signal.SIGTERM, ...)`.
      - Em loop `while not stop_requested`: execute `pipeline.run_once()`, imprima resumo dos relatórios, incremente contador de ciclos (saindo se `max_cycles` atingido) e aguarde `interval` em fatias de 1 segundo para responder rápido a `Ctrl+C`.
      - Garanta `api_client.close()` no bloco `finally`.

---

## Passo 2 — Registrar os subcomandos no `argparse` de `src/email_monitor/cli.py`
1. Dentro de `main()`, mantenha `db-init` e `serve` e adicione ao `subparsers`:
   - `check-llm`: sem argumentos obrigatórios.
   - `simulate`:
     - `--from` (`dest="sender_email"`, obrigatório)
     - `--name` (`dest="sender_name"`, default `"Cliente Teste"`)
     - `--subject` (obrigatório)
     - `--body` (obrigatório)
     - `--mode` (`choices=["dry_run", "draft", "auto_send"]`, default `"dry_run"`)
   - `run-once`:
     - `--limit` (`type=int`, default `None`)
   - `watch`:
     - `--interval` (`type=int`, default `None`)
2. Despache cada comando chamando a respectiva função (`run_check_llm`, `run_simulate`, `build_runtime_pipeline` + `run_once`, `run_watch_loop`).

---

## Passo 3 — Atualizar `README.md` com instruções de uso do OpenCode Go e CLI
1. Abra `README.md`.
2. Adicione seção **"Configurando o OpenCode Go e Monitor de E-mails"** documentando:
   - Como preencher `OPENCODE_API_KEY`, `OPENCODE_BASE_URL=https://opencode.ai/zen/go/v1` e `OPENCODE_MODEL` no `.env`.
   - Sequência recomendada de validação:
     1. `appointments-api serve` (em um terminal)
     2. `appointments-api check-llm` (valida chave e catálogo `/models`)
     3. `appointments-api simulate --from cliente@teste.com --subject "Consulta" --body "Quero marcar segunda as 14h" --mode dry_run`
     4. `appointments-api run-once --limit 5`
     5. `appointments-api watch --interval 30`

---

## Passo 4 — Criar o arquivo de testes `tests/test_cli_monitor.py`
1. Crie `test_cli_monitor.py` dentro da pasta `tests/`.
2. Implemente os seguintes testes usando `monkeypatch` e mocks (sem chamar rede real nem Gmail real):
   - `test_run_check_llm_lists_models_and_invokes_model`: mocka `fetch_opencode_models` e `build_chat_model`, verifica saída impressa com `capsys` e retorno `0`.
   - `test_run_simulate_processes_synthetic_email_in_dry_run`: mocka `build_chat_model` + usa `api_client` (`TestClient` do FastAPI) e verifica que o relatório impresso contém `outcome_status == "dry_run"`.
   - `test_cli_run_once_and_watch_single_cycle`: mocka `build_runtime_pipeline`, chama `main()` com `["run-once", "--limit", "3"]` e `run_watch_loop(..., max_cycles=1)` verificando invocação limpa e fechamento de `api_client`.

---

## Passo 5 — Validar, executar smoke test real (opcional) e commitar atomicamente
1. Execute os testes automatizados:
   ```bash
   .venv/bin/pytest -v tests/test_cli_monitor.py
   .venv/bin/pytest -v libs/gmail-client/tests tests
   ```
2. *(Opcional, com `OPENCODE_API_KEY` preenchida no `.env`):* rode `.venv/bin/appointments-api check-llm` e `.venv/bin/appointments-api simulate ... --mode dry_run`.
3. Atualize o `- **Status:**` em [TASK-04-cli-monitor-e-smoke-opencode-go.md](./TASK-04-cli-monitor-e-smoke-opencode-go.md) para `Concluída`.
4. Commit atômico:
   ```bash
   git add src/email_monitor/cli.py README.md tests/test_cli_monitor.py tasks/llm/TASK-04-cli-monitor-e-smoke-opencode-go.md
   git commit -m "feat(cli): implement TASK-LLM-04 monitor commands and OpenCode Go checks"
   ```
