# TASK-GOOGLE-01 — Fábrica `ChatGoogleGenerativeAI` e catálogo nativo `/v1beta/models`

- **Status:** Concluída e validada offline em `tests/test_llm_factory.py` e no catálogo real Google `/v1beta/models` (52 modelos).
- **Pré-requisito:** [TASK-GOOGLE-00](./TASK-00-config-e-dependencia-google.md)
- **Índice:** [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md)
- **Implementação:** [Passo a passo](./TASK-01-fabrica-e-catalogo-google-passo-a-passo.md)

## Objetivo

Atualizar `src/email_monitor/agent/llm.py` e as reexportações em `src/email_monitor/agent/__init__.py` para suportar o conector nativo do Google (`ChatGoogleGenerativeAI` de `langchain-google-genai`) e a descoberta de modelos via API nativa Gemini (`/v1beta/models`), mantendo despacho limpo para `openai_compat` (`ChatOpenAI` e `fetch_opencode_models`) sem dependência de Gmail ou PostgreSQL.

## Escopo

- **Fábrica de modelos (`build_chat_model(settings)`):**
  - Validar credenciais antes da instanciação com `settings.validate_llm_credentials()`, convertendo `ValueError` em `LLMConfigurationError`.
  - Quando `settings.llm_provider == "google"`, instanciar `ChatGoogleGenerativeAI` com:
    - `model=settings.google_model.strip()`
    - `google_api_key=settings.google_api_key.get_secret_value().strip()`
    - `base_url` normalizada quando informada em `settings.google_base_url` (raiz nativa, sem sufixos como `/v1beta/openai/` ou `/v1beta/`, omitindo o parâmetro se vazia)
    - `temperature=settings.llm_temperature`
    - `timeout=settings.llm_timeout_seconds`
  - Quando `settings.llm_provider == "openai_compat"`, manter a instanciação existente de `ChatOpenAI` com `opencode_model`, `opencode_base_url`, `opencode_api_key`, `llm_temperature` e `llm_timeout_seconds`.
  - Levantar `LLMConfigurationError` caso `llm_provider` não seja suportado.
- **Descoberta de catálogo nativo (`fetch_google_models` e `fetch_llm_models`):**
  - Implementar `fetch_google_models(settings, *, http_client=None) -> list[str]` consultando `GET {base_url}/v1beta/models` (respeitando `settings.google_models_url` quando configurado ou derivando de `settings.google_base_url` normalizada).
  - Enviar a chave exclusivamente no header `x-goog-api-key` — nunca em query string (`?key=...`).
  - Suportar paginação por `nextPageToken` (enviando `pageToken` nas páginas seguintes até esgotar o catálogo).
  - Filtrar apenas entradas cujo campo `supportedGenerationMethods` contenha `"generateContent"`.
  - Normalizar os nomes removendo o prefixo `"models/"`, deduplicando e ordenando a lista resultante.
  - Redatar `GOOGLE_API_KEY` via `_redact_secret` em qualquer exceção de transporte (`httpx.HTTPError`) ou resposta HTTP diferente de `200` antes de levantar `LLMConfigurationError`.
  - Implementar `fetch_llm_models(settings, *, http_client=None) -> list[str]` despachando para `fetch_google_models` (`"google"`) ou `fetch_opencode_models` (`"openai_compat"`), mantendo `fetch_opencode_models` disponível.
- **Reexportação de pacote:**
  - Exportar `fetch_google_models` e `fetch_llm_models` em `src/email_monitor/agent/__init__.py` (`__all__`), preservando `LLMConfigurationError`, `build_chat_model` e `fetch_opencode_models`.

## Aceite

Validar com testes unitários offline em `tests/test_llm_factory.py` usando `httpx.MockTransport`, credenciais fictícias e sem dependência de PostgreSQL (sem fixtures que exijam `TEST_DATABASE_URL` ou trunquem tabelas):

1. `build_chat_model(settings)` falha com `LLMConfigurationError` quando `GOOGLE_API_KEY` estiver ausente ou inválida.
2. `build_chat_model(settings)` instancia `ChatGoogleGenerativeAI` para `llm_provider="google"` com `model`, `base_url` normalizada, `temperature`, `timeout` e compatibilidade com `bind_tools(build_scheduling_tools(...))`, e despacha corretamente para `ChatOpenAI` quando `llm_provider="openai_compat"`.
3. `fetch_google_models` e `fetch_llm_models` enviam o header `x-goog-api-key` sem expor a chave na URL, percorrem paginação com `nextPageToken`, filtram por `generateContent` em `supportedGenerationMethods` e normalizam o prefixo `models/`.
4. Erros HTTP (`status_code != 200`) e falhas de transporte (`httpx.HTTPError`) em `fetch_google_models` levantam `LLMConfigurationError` com `GOOGLE_API_KEY` redatada.
