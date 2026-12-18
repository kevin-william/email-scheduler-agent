# TASK-GOOGLE-00 — Dependência, `Settings` e normalização de `GOOGLE_*`

- **Status:** Concluída e validada em `tests/test_config.py` e `tests/test_llm_factory.py`.
- **Pré-requisitos:** Remoção de modos simulados e `preflight` obrigatório concluídos (primeira tarefa da migração Google).
- **Índice:** [TASKS_GOOGLE.md](../../TASKS_GOOGLE.md)
- **Plano:** [PLAN_GOOGLE.md](../../PLAN_GOOGLE.md)
- **Implementação:** [Passo a passo](./TASK-00-config-e-dependencia-google-passo-a-passo.md)

## Objetivo

Preparar o empacotamento e a camada de configuração (`src/email_monitor/config.py` e `.env.example`) para o conector nativo do Google GenAI (`langchain-google-genai`), definindo `LLM_PROVIDER="google"` como padrão, validando credenciais conforme o provedor selecionado e garantindo a normalização defensiva de `GOOGLE_BASE_URL` sem modo demo/simulado.

## Escopo

- **`pyproject.toml`:** adicionar `"langchain-google-genai>=4.0.0"` em `project.dependencies`, mantendo as dependências existentes (`langchain>=0.3.0`, `langchain-core>=0.3.0`, `langchain-openai>=0.2.0`, `langgraph>=0.2.0`, `httpx>=0.27.0`).
- **`src/email_monitor/config.py`:** adicionar em `Settings`:
  - `llm_provider: Literal["google", "openai_compat"] = "google"` (`LLM_PROVIDER`).
  - `google_api_key: SecretStr = Field(default=SecretStr(""))` (`GOOGLE_API_KEY`).
  - `google_base_url: str = "https://generativelanguage.googleapis.com"` (`GOOGLE_BASE_URL`).
  - `google_models_url: str = ""` (`GOOGLE_MODELS_URL`, opcional; quando vazio, derivado de `google_base_url` + `"/v1beta/models"`).
  - `google_model: str = "gemini-2.5-flash"` (ou valor configurado no ambiente via `GOOGLE_MODEL`, ex.: `gemini-4-hydrogen`).
- **`.env.example`:** documentar `LLM_PROVIDER=google` e as variáveis `GOOGLE_API_KEY`, `GOOGLE_BASE_URL`, `GOOGLE_MODELS_URL` e `GOOGLE_MODEL` com a base canônica `https://generativelanguage.googleapis.com`, preservando as variáveis `OPENCODE_*` em seção comentada/legada para uso opcional com `LLM_PROVIDER=openai_compat` e mantendo `ACTION_MODE=draft` (sem `simulate`, `dry_run` ou modo demo).
- **Normalização e validação em `Settings` (`src/email_monitor/config.py`):**
  - Normalizar defensivamente `google_base_url` (e `google_models_url`, quando preenchido) com `field_validator`.
  - Tornar `validate_llm_credentials()` sensível a `llm_provider`, mantendo rejeição de strings vazias e placeholders em `_PLACEHOLDER_API_KEYS`.

## Tratamento crítico de `GOOGLE_BASE_URL`

O arquivo `.env` de origem pode conter `GOOGLE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/` (formato usado por clientes OpenAI-compatíveis). Porém, o conector nativo `ChatGoogleGenerativeAI` (baseado no SDK oficial `google-genai`) concatena os endpoints nativos da API Gemini (`/v1beta/models/{model}:generateContent` e `/v1beta/models`) diretamente sobre `base_url`. Caso o sufixo `/v1beta/openai/` seja preservado, as requisições nativas resultam em `HTTP 404`.

Para eliminar essa falha de forma determinística:

1. A URL base canônica para o conector nativo deve ser **`https://generativelanguage.googleapis.com`** (raiz sem sufixo de versão ou `/openai`).
2. `Settings` deve aplicar normalização defensiva em `google_base_url` (via `@field_validator("google_base_url", mode="before")`), removendo espaços, barras finais e os sufixos incompatíveis `/v1beta/openai/`, `/v1beta/openai`, `/v1beta/` e `/v1beta` (case-insensitive no path final), de modo que `https://generativelanguage.googleapis.com/v1beta/openai/` seja convertido automaticamente em `https://generativelanguage.googleapis.com`.
3. Caso `google_models_url` (`GOOGLE_MODELS_URL`) não seja informado explicitamente no `.env`, `Settings` deve expor uma propriedade/helper de resolução (ex.: `resolved_google_models_url`) retornando `f"{self.google_base_url}/v1beta/models"` (ou o valor explícito de `google_models_url.strip()` quando configurado).

## Validação sensível ao `llm_provider`

O método `Settings.validate_llm_credentials(self) -> None` deve validar estritamente as credenciais do provedor ativo, sem fallback silencioso nem modo simulado:

- **`llm_provider == "google"`:**
  - `GOOGLE_API_KEY`: `google_api_key.get_secret_value().strip()` não pode ser vazio nem pertencer a `_PLACEHOLDER_API_KEYS` (incluindo placeholders como `"changeme"`, `"your-api-key"`, `"sua-chave"`, `"sk-placeholder"`, `"google-api-key"`, `"your-google-api-key"`).
  - `GOOGLE_BASE_URL`: `google_base_url.strip()` não pode ser vazio.
  - `GOOGLE_MODEL`: `google_model.strip()` não pode ser vazio.
  - Catálogo de modelos: a URL efetiva (`google_models_url.strip()` ou `f"{google_base_url}/v1beta/models"`) não pode ser vazia.
- **`llm_provider == "openai_compat"`:**
  - Preserva a validação já existente para `OPENCODE_API_KEY`, `OPENCODE_BASE_URL`, `OPENCODE_MODELS_URL` e `OPENCODE_MODEL`, rejeitando valores vazios e placeholders em `_PLACEHOLDER_API_KEYS`.
- **`validate_runtime_credentials()`:** continua invocando `validate_llm_credentials()` e `validate_gmail_credentials()`, mantendo `ACTION_MODE` restrito a `"draft"` ou `"auto_send"`.

## Como as peças se encaixam

- **Fábrica e catálogo (`TASK-GOOGLE-01`):** `src/email_monitor/agent/llm.py` consumirá `settings.llm_provider`, `settings.google_api_key`, `settings.google_base_url` (já normalizado), `settings.google_models_url` e `settings.google_model` para instanciar `ChatGoogleGenerativeAI` e consultar `GET /v1beta/models` via header `x-goog-api-key`.
- **Testes existentes:** ao alterar o padrão de `llm_provider` para `"google"`, casos legados em `tests/test_llm_factory.py` e `tests/test_preflight.py` que instanciam `Settings(_env_file=None, opencode_api_key=...)` sem informar `llm_provider` passarão a exigir `llm_provider="openai_compat"` (tratamento a ser concluído junto à migração da fábrica/preflight ou atualizado nos testes de configuração).

## Aceite

1. `pyproject.toml` declara `"langchain-google-genai>=4.0.0"` em `dependencies`.
2. `Settings(_env_file=None)` possui `llm_provider == "google"`, `google_base_url == "https://generativelanguage.googleapis.com"`, `google_models_url`, `google_model` e `google_api_key` como `SecretStr`, sem campos ou flags de modo demo/simulado.
3. `Settings(_env_file=None, google_base_url="https://generativelanguage.googleapis.com/v1beta/openai/")` normaliza `google_base_url` para `"https://generativelanguage.googleapis.com"`.
4. `validate_llm_credentials()` rejeita `GOOGLE_API_KEY`, `GOOGLE_BASE_URL` e `GOOGLE_MODEL` vazios ou com placeholders quando `llm_provider="google"`, e valida `OPENCODE_*` quando `llm_provider="openai_compat"`.
5. `.env.example` documenta `LLM_PROVIDER=google` e as variáveis `GOOGLE_*` sem expor segredos reais.
