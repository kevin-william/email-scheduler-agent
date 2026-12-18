# Passo a passo — TASK-GOOGLE-01

[Especificação da fábrica e catálogo Google](./TASK-01-fabrica-e-catalogo-google.md)

1. Em `src/email_monitor/agent/llm.py`, importe `ChatGoogleGenerativeAI` de `langchain_google_genai` mantendo `ChatOpenAI` de `langchain_openai`. Preserve `_redact_secret` e `LLMConfigurationError` como fronteira única de erro de configuração e catálogo.
2. Atualize `build_chat_model(settings: Settings)` para chamar `settings.validate_llm_credentials()` (convertendo `ValueError` em `LLMConfigurationError`) e despachar por `settings.llm_provider`:
   - Em `"google"`, extraia `google_api_key = settings.google_api_key.get_secret_value().strip()`, normalize `base_url` a partir de `settings.google_base_url` (removendo `/` final e eventuais sufixos de compatibilidade como `/v1beta/openai` ou `/v1beta` caso ainda cheguem na string) e instancie `ChatGoogleGenerativeAI` com `model=settings.google_model.strip()`, `google_api_key`, `base_url` (quando informada), `temperature=settings.llm_temperature` e `timeout=settings.llm_timeout_seconds`.
   - Em `"openai_compat"`, mantenha o retorno de `ChatOpenAI` com `opencode_model`, `opencode_base_url`, `opencode_api_key`, `llm_temperature` e `llm_timeout_seconds`.
   - Para qualquer outro valor de `llm_provider`, levante `LLMConfigurationError`.
3. Implemente `fetch_google_models(settings: Settings, *, http_client: httpx.Client | None = None) -> list[str]`:
   - Valide `settings.validate_llm_credentials()` e resolva a URL de listagem (`{base_url}/v1beta/models` ou `settings.google_models_url.strip()` quando explícita).
   - Envie `GET` com o header `{"x-goog-api-key": api_key}` (sem nunca anexar `?key=` à URL).
   - Itere enquanto `payload.get("nextPageToken")` estiver presente (protegendo contra token repetido), passando `params={"pageToken": page_token}` nas requisições seguintes, usando `http_client` quando fornecido ou um `httpx.Client(timeout=settings.llm_timeout_seconds)` temporário.
   - Capture `httpx.HTTPError` e trate `response.status_code != 200` aplicando `_redact_secret(..., api_key)` tanto na mensagem de exceção quanto no corpo da resposta antes de levantar `LLMConfigurationError`.
   - Filtre `payload.get("models", [])` mantendo apenas itens com `"generateContent"` em `supportedGenerationMethods`, remova o prefixo `"models/"` de `item["name"]`, deduplice e retorne a lista ordenada.
4. Implemente `fetch_llm_models(settings: Settings, *, http_client: httpx.Client | None = None) -> list[str]` para despachar entre `fetch_google_models` (`"google"`) e `fetch_opencode_models` (`"openai_compat"`), mantendo `fetch_opencode_models` intacta.
5. Em `src/email_monitor/agent/__init__.py`, importe e adicione `fetch_google_models` e `fetch_llm_models` ao `__all__`.
6. Em `tests/test_llm_factory.py`, adicione testes unitários offline com `httpx.MockTransport` (sem banco PostgreSQL):
   - Validação de erro quando `GOOGLE_API_KEY` estiver ausente;
   - Montagem de `ChatGoogleGenerativeAI` com `base_url` normalizada, `temperature`, `timeout` e `bind_tools(build_scheduling_tools(...))`;
   - Despacho para `ChatOpenAI` em `llm_provider="openai_compat"`;
   - Paginação via `nextPageToken`, filtragem por `generateContent`, remoção do prefixo `models/`, envio de `x-goog-api-key` sem query string e redação da chave em erros HTTP e `httpx.HTTPError`.
7. Execute `.venv/bin/pytest tests/test_llm_factory.py` e confirme que todos os testes da fábrica passam sem acesso de rede nem banco.
