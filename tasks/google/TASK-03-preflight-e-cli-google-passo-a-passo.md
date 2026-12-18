# Passo a passo — TASK-GOOGLE-03

[Especificação de preflight e CLI Google](./TASK-03-preflight-e-cli-google.md)

1. Em `src/email_monitor/preflight.py`, atualize os imports de `email_monitor.agent.llm` para usar `fetch_llm_models` no lugar de `fetch_opencode_models` (mantendo `build_chat_model` e `LLMConfigurationError`).
2. Em `verify_llm_access` (`src/email_monitor/preflight.py`), selecione o modelo e a chave de acordo com `settings.llm_provider`:
   - Quando `llm_provider == "google"`, use `settings.google_model.strip()` e `settings.google_api_key.get_secret_value()`.
   - Consulte `fetch_llm_models(settings, http_client=http_client)`, que no modo Google consulta `/v1beta/models` via header `x-goog-api-key` e retorna apenas os IDs com suporte a `generateContent`.
   - Caso o modelo configurado não esteja no catálogo retornado, falhe com `PreflightError` indicando `GOOGLE_MODEL` (e o suporte exigido a `generateContent`) sem expor a chave.
   - Ao instanciar `llm_factory(settings)` (`ChatGoogleGenerativeAI` no provedor Google) e invocar `llm.bind_tools([ping_tool])` com `HumanMessage(content="Chame a tool ping com message='ok'.")`, aplique `redact_secret(..., api_key)` em toda exceção (`LLMConfigurationError` ou `Exception` genérica) antes de relançar `PreflightError`, garantindo que `GOOGLE_API_KEY` nunca apareça no texto de erro.
   - Valide que a resposta é `AIMessage` contendo chamada à tool `ping` compatível com `PingInput`.
3. Em `run_preflight` (`src/email_monitor/preflight.py`), preserve a validação obrigatória em cascata (`validate_runtime_credentials`, `verify_database_access`, `verify_api_access`, `verify_llm_access`, `verify_gmail_access`) e o retorno de `PreflightReport` com `llm_model` e `catalog_count` do provedor ativo. Ajuste docstrings e mensagens de erro para refletir o provedor configurado (sem referenciar exclusivamente OpenCode Go).
4. Em `src/email_monitor/cli.py`, atualize `_run_check_llm`, `_run_preflight` e os textos `help` em `build_parser()`:
   - Em `_run_check_llm`, exiba o provedor ativo (ex.: `Google GenAI` quando `llm_provider == "google"`), o total de modelos compatíveis no catálogo, a confirmação de `GOOGLE_MODEL` e o resultado da tool call `ping`; em caso de `PreflightError`, imprima em `stderr` com código de saída `1` e sem expor `GOOGLE_API_KEY`.
   - Em `_run_preflight`, informe o provedor LLM validado junto ao modelo e contagem do catálogo no resumo aprovado.
   - Em `_run_once` e `_run_watch`, preserve o `run_preflight` obrigatório antes do processamento, o uso de `build_chat_model(settings)`, a validação de `--limit`/`--interval` positivos, o encerramento gracioso via `SIGINT`/`SIGTERM` em `watch`, o fechamento do `httpx.Client` e a ausência total de `simulate` ou `dry_run`.
5. Atualize `tests/test_preflight.py` para cobrir o provedor padrão `llm_provider="google"`:
   - Ajuste `_valid_settings` para configurar `llm_provider="google"`, `google_api_key`, `google_base_url` e `google_model`.
   - Simule respostas `/v1beta/models` no `httpx.MockTransport` (com `models/...` e `supportedGenerationMethods: ["generateContent"]`), validando envio do header `x-goog-api-key` e ausência de `?key=` na URL.
   - Adicione testes para modelo ausente do catálogo, modelo sem `generateContent`, falha na tool `ping` e redação de `GOOGLE_API_KEY` via `redact_secret` quando erros de catálogo ou invocação contiverem a chave.
6. Atualize `tests/test_cli_monitor.py` para cobrir `check-llm`, `preflight`, `run-once` e `watch` com `llm_provider="google"`:
   - Ajuste `_configured_settings` para usar `google_api_key`, `google_base_url` e `google_model`.
   - Verifique `check-llm` aprovado e falhas (modelo fora do catálogo, ausência de tool call `ping`, erro HTTP no catálogo sem vazar `GOOGLE_API_KEY`).
   - Verifique `preflight` falhando para `GOOGLE_API_KEY` ausente/placeholder e aprovando com relatório Google, além de manter testes de erro `2` para `simulate`, aborto de `run-once` quando `preflight` falha, respeito a `--limit`, `SIGINT`/`SIGTERM` no `watch` e fechamento do `httpx.Client`.
7. Atualize `README.md` documentando as variáveis do provedor Google (`LLM_PROVIDER=google`, `GOOGLE_API_KEY`, `GOOGLE_BASE_URL`, `GOOGLE_MODELS_URL`, `GOOGLE_MODEL`), a política sem modo demo/simulado (`ACTION_MODE=draft` ou `auto_send`, destacando que `draft` persiste alterações na agenda) e a sequência de validação real (`db-init`, `serve`, `check-llm`, `preflight`, `run-once`, `watch`).
