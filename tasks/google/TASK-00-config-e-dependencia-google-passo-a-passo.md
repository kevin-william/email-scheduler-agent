# Passo a passo — TASK-GOOGLE-00

[Especificação da tarefa](./TASK-00-config-e-dependencia-google.md) · [Índice](./../../TASKS_GOOGLE.md)

1. **Adicionar a dependência nativa do Google em `pyproject.toml`:**
   - Em `[project].dependencies`, adicione `"langchain-google-genai>=4.0.0"` logo após `"langchain-openai>=0.2.0"`.
   - Não remova `"langchain-openai>=0.2.0"`, pois ela permanece suportada para `LLM_PROVIDER=openai_compat` até a conclusão da migração.

2. **Adicionar os campos Google e `llm_provider` em `src/email_monitor/config.py`:**
   - Amplie `_PLACEHOLDER_API_KEYS` para cobrir também placeholders comuns de chave Google (ex.: `"google-api-key"`, `"your-google-api-key"`, `"sua-chave-google"`), mantendo os valores existentes (`"changeme"`, `"your-api-key"`, `"sua-chave"`, `"opencode-api-key"`, `"sk-placeholder"`).
   - Na classe `Settings(BaseSettings)`, adicione a seção de seleção de provedor e configuração nativa do Google:
     - `llm_provider: Literal["google", "openai_compat"] = "google"`
     - `google_api_key: SecretStr = Field(default=SecretStr(""))`
     - `google_base_url: str = "https://generativelanguage.googleapis.com"`
     - `google_models_url: str = ""`
     - `google_model: str = "gemini-2.5-flash"`
   - Mantenha `opencode_api_key`, `opencode_base_url`, `opencode_models_url`, `opencode_model`, `llm_temperature`, `llm_timeout_seconds` e `llm_max_iterations`, sem introduzir qualquer flag de modo demo/simulado (`simulate` / `dry_run`).

3. **Implementar a normalização defensiva de `GOOGLE_BASE_URL` em `Settings`:**
   - Adicione um `@field_validator("google_base_url", mode="before")` na classe `Settings` que:
     1. Converta `None` para `""` e faça `.strip()` no texto.
     2. Remova barras finais (`/`).
     3. Remova os sufixos incompatíveis com o SDK `google-genai` (`/v1beta/openai`, `/v1beta`, `/v1/openai` — independente de barra final ou maiúsculas/minúsculas no sufixo), retornando a raiz nativa (ex.: `"https://generativelanguage.googleapis.com/v1beta/openai/"` → `"https://generativelanguage.googleapis.com"`).
   - Adicione uma propriedade `resolved_google_models_url` (ou método equivalente em `Settings`) que retorne `self.google_models_url.strip()` se preenchido, ou `f"{self.google_base_url}/v1beta/models"` quando `google_models_url` estiver vazio (retornando `""` se `google_base_url` também estiver vazio).

4. **Atualizar `validate_llm_credentials()` em `src/email_monitor/config.py`:**
   - Torne `Settings.validate_llm_credentials(self) -> None` sensível a `self.llm_provider`:
     - Se `self.llm_provider == "google"`:
       - Leia `api_key = self.google_api_key.get_secret_value().strip()` e levante `ValueError` citando `GOOGLE_API_KEY` caso esteja vazio ou em `_PLACEHOLDER_API_KEYS`.
       - Valide `self.google_base_url.strip()` (erro citando `GOOGLE_BASE_URL`), `self.resolved_google_models_url.strip()` (erro citando `GOOGLE_MODELS_URL` / `GOOGLE_BASE_URL`) e `self.google_model.strip()` (erro citando `GOOGLE_MODEL`).
     - Se `self.llm_provider == "openai_compat"`:
       - Execute exatamente as validações atuais para `OPENCODE_API_KEY`, `OPENCODE_BASE_URL`, `OPENCODE_MODELS_URL` e `OPENCODE_MODEL`.
   - Mantenha `validate_gmail_credentials()` e `validate_runtime_credentials()` intactos (continuando a chamar `self.validate_llm_credentials()`).

5. **Atualizar `.env.example`:**
   - Substitua ou reorganize a seção `# LLM` para definir `LLM_PROVIDER=google` como padrão e documentar as variáveis do conector nativo Google:
     - `LLM_PROVIDER=google`
     - `GOOGLE_API_KEY=`
     - `GOOGLE_BASE_URL=https://generativelanguage.googleapis.com`
     - `GOOGLE_MODELS_URL=https://generativelanguage.googleapis.com/v1beta/models` (ou comentada como opcional derivada de `GOOGLE_BASE_URL`)
     - `GOOGLE_MODEL=gemini-2.5-flash` (com nota indicando usar o ID do modelo disponível no catálogo)
   - Mantenha `LLM_TEMPERATURE=0.0`, `LLM_TIMEOUT_SECONDS=60.0`, `LLM_MAX_ITERATIONS=8` e `ACTION_MODE=draft`.
   - Mantenha as variáveis `OPENCODE_API_KEY`, `OPENCODE_BASE_URL`, `OPENCODE_MODELS_URL` e `OPENCODE_MODEL` documentadas como opção para `LLM_PROVIDER=openai_compat`.
   - Não leia nem copie segredos reais do `.env` para `.env.example` ou código.

6. **Verificar com testes unitários isolados (sem banco de dados e sem rede):**
   - Adicione testes de configuração (em `tests/test_config.py` ou seção dedicada sem fixture de PostgreSQL) cobrindo:
     - Valores padrão de `Settings(_env_file=None)` (`llm_provider == "google"`, `google_base_url == "https://generativelanguage.googleapis.com"`).
     - Normalização de `GOOGLE_BASE_URL` com `/v1beta/openai/`, `/v1beta/openai`, `/v1beta/` e barra final.
     - Rejeição de `GOOGLE_API_KEY` vazia ou placeholder, `GOOGLE_BASE_URL` vazia e `GOOGLE_MODEL` vazio quando `llm_provider="google"`.
     - Validação do ramo `llm_provider="openai_compat"` rejeitando `OPENCODE_API_KEY` vazia/placeholder e aceitando credenciais válidas mesmo sem `GOOGLE_API_KEY`.
   - Observação: como o padrão de `llm_provider` muda para `"google"`, os testes legados em `tests/test_llm_factory.py` e `tests/test_preflight.py` que ainda testam OpenCode Go sem passar `llm_provider="openai_compat"` precisarão ser ajustados nas etapas seguintes (`TASK-GOOGLE-01` e `TASK-GOOGLE-03`) ou já receber `llm_provider="openai_compat"` explícito.
