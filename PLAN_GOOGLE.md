# Plano de Migração e Suporte ao Conector Nativo do Google (`langchain-google-genai`)

> **Modo:** Planejamento (sem alteração de código nesta etapa)  
> **Projeto:** `/home/napster/repositorios/python/30-exercicios/exercicio-01-email-monitor`  
> **Índice de Tarefas:** [TASKS_GOOGLE.md](./TASKS_GOOGLE.md)  
> **Diretório das Tarefas:** [`tasks/google/`](./tasks/google/)

---

## 1. Objetivo e Motivação

Substituir a dependência operacional exclusiva do endpoint OpenCode Go (que restringe uso de chat/texto a *coding agents*) pelo **conector nativo do Google GenAI** (`langchain-google-genai` / `ChatGoogleGenerativeAI`), consumindo diretamente as variáveis já definidas no `.env` (`GOOGLE_API_KEY`, `GOOGLE_BASE_URL`, `GOOGLE_MODEL`) e preservando a arquitetura existente:

- **Sem modo demo/simulado:** mantém remoção total de `simulate` e `dry_run`, com `ACTION_MODE=draft` (padrão seguro) ou `auto_send`.
- **Preflight obrigatório:** validação *fail-fast* de PostgreSQL, API FastAPI, conector nativo do Google e Gmail IMAP/SMTP antes de `run-once` e `watch`.
- **Extensibilidade futura:** introduzir seleção explícita de provedor (`LLM_PROVIDER`, com padrão `"google"`) para permitir acoplar outros provedores posteriormente sem quebrar contratos da triagem, das *tools* ou do grafo LangGraph.

---

## 2. Diagnóstico Atual do Repositório e do `.env`

### 2.1 Variáveis presentes no `.env` (sem exposição de segredos)
- `GOOGLE_API_KEY`: preenchida.
- `GOOGLE_BASE_URL`: atualmente preenchida com `https://generativelanguage.googleapis.com/v1beta/openai/`.
- `GOOGLE_MODEL`: atualmente preenchida com `gemini-4-hydrogen`.
- Variáveis legadas ainda presentes no `.env`: `OPENCODE_API_KEY`, `OPENCODE_BASE_URL`, `OPENCODE_MODEL`.

### 2.2 Pontos de atenção técnicos identificados
1. **Dependência ausente no projeto:** `pyproject.toml` e `.venv` possuem `langchain==1.4.10`, `langchain-core==1.7.7` e `langchain-openai==1.7.4`, mas **não** possuem `langchain-google-genai` instalado.
2. **Incompatibilidade de sufixo `/v1beta/openai/` no conector nativo:**
   - `langchain-google-genai` (`>=4.0.0`, baseado no SDK oficial `google-genai`) utiliza a API nativa Gemini (`/v1beta/models/{model}:generateContent` e listagem `/v1beta/models`), e **não** o caminho OpenAI-compatible (`/v1beta/openai/`).
   - Se `https://generativelanguage.googleapis.com/v1beta/openai/` for passado diretamente em `base_url` do `ChatGoogleGenerativeAI`, o SDK concatenará os caminhos nativos sobre `/v1beta/openai/`, causando `HTTP 404`.
   - **Decisão arquitetural:** adotar `https://generativelanguage.googleapis.com` como base URL canônica do conector nativo do Google, implementar normalização defensiva em `Settings` caso `GOOGLE_BASE_URL` venha com sufixo `/v1beta/openai/` ou `/v1beta/`, e ajustar o `.env` para o formato canônico.
3. **Header de autenticação na descoberta de catálogo:**
   - A listagem REST nativa de modelos Gemini (`GET {base_url}/v1beta/models`) aceita o header `x-goog-api-key: <GOOGLE_API_KEY>`.
   - **Regra de segurança:** nunca enviar `GOOGLE_API_KEY` como *query parameter* (`?key=...`), evitando vazamento em URLs de erro, logs HTTP ou tracebacks; manter redação explícita da chave em toda exceção tratada.
4. **Formato de saída de `AIMessage.content` e *Tool Calling* no Gemini:**
   - Modelos Gemini via `ChatGoogleGenerativeAI` podem retornar `AIMessage.content` como lista de blocos estruturados (ex.: `[{"type": "text", "text": "..."}]`) e metadados de raciocínio/assinatura (`thought_signature`) junto a `tool_calls`.
   - `graph.py` já possui `_extract_message_text`, mas `agent/chains.py` atualmente encadeia `StrOutputParser()`. Será necessário garantir normalização segura de blocos de conteúdo na chain de triagem e testar o ciclo completo `bind_tools` → `tool_calls` → `ToolMessage` sem corromper mensagens no `AgentGraphState`.
5. **Ambiente local observado na execução anterior:**
   - Porta `8000` ocupada por outro processo no host (`FastAPI /health` retornou `404`), exigindo ajuste de porta livre (ex.: `8001`) caso a porta `8000` siga em uso.
   - Credencial Gmail IMAP/SMTP precisa estar válida no `.env` para aprovação completa do `preflight` e execução de `run-once`.

---

## 3. Arquitetura Alvo da Integração Google Nativa

```text
.env (GOOGLE_API_KEY, GOOGLE_BASE_URL, GOOGLE_MODEL, LLM_PROVIDER=google)
   │
   ▼
config.py (Settings)
   ├─ llm_provider: Literal["google", "openai_compat"] = "google"
   ├─ google_api_key: SecretStr (rejeita vazio e placeholders)
   ├─ google_base_url: str (normalizado para raiz nativa sem /v1beta/openai/)
   ├─ google_models_url: str (opcional; derivado de google_base_url + "/v1beta/models")
   └─ google_model: str
   │
   ▼
agent/llm.py
   ├─ build_chat_model(settings) -> ChatGoogleGenerativeAI (quando llm_provider == "google")
   └─ fetch_llm_models(settings) -> GET /v1beta/models via header x-goog-api-key (filtra generateContent, remove prefixo "models/")
   │
   ▼
agent/chains.py + agent/graph.py + agent/tools.py
   ├─ chains.py: extração resiliente de texto/blocos antes do parser JSON estrito
   ├─ graph.py: preservação de AIMessage/ToolMessage e thought_signature com ChatGoogleGenerativeAI
   └─ tools.py: schemas Pydantic compatíveis com Gemini function calling
   │
   ▼
preflight.py + cli.py
   ├─ check-llm: valida catálogo Google + presença de GOOGLE_MODEL + tool call "ping"
   ├─ preflight: valida Postgres + FastAPI /health + Google LLM + Gmail IMAP/SMTP
   └─ run-once / watch: executam preflight obrigatório no startup
```

---

## 4. Plano Priorizado em Tarefas Atômicas

| ID | Título | Dependências | Escopo Principal | Arquivo(s) em `tasks/google/` |
|---|---|---|---|---|
| **TASK-GOOGLE-00** | Dependência, `Settings` e normalização de `GOOGLE_*` | — | `pyproject.toml`, `.env.example`, `.env`, `config.py` | [TASK-00](./tasks/google/TASK-00-config-e-dependencia-google.md) |
| **TASK-GOOGLE-01** | Fábrica `ChatGoogleGenerativeAI` e catálogo nativo `/v1beta/models` | TASK-GOOGLE-00 | `agent/llm.py`, `agent/__init__.py`, `tests/test_llm_factory.py` | [TASK-01](./tasks/google/TASK-01-fabrica-e-catalogo-google.md) |
| **TASK-GOOGLE-02** | Compatibilidade de triagem LCEL e LangGraph com Gemini | TASK-GOOGLE-01 | `agent/chains.py`, `agent/graph.py`, `agent/tools.py`, testes unitários | [TASK-02](./tasks/google/TASK-02-triagem-e-langgraph-gemini.md) |
| **TASK-GOOGLE-03** | `preflight`, CLI e documentação para provedor Google | TASK-GOOGLE-01, TASK-GOOGLE-02 | `preflight.py`, `cli.py`, `tests/test_preflight.py`, `tests/test_cli_monitor.py`, `README.md` | [TASK-03](./tasks/google/TASK-03-preflight-e-cli-google.md) |
| **TASK-GOOGLE-04** | Provisionamento `.venv`/`.env` e validação E2E real | TASK-GOOGLE-00..03 | `.venv`, `.env`, PostgreSQL descartável + serviços reais | [TASK-04](./tasks/google/TASK-04-validacao-e2e-google-real.md) |

---

## 5. Riscos, Mitigações e Critérios de Aceite Globais

| Risco | Impacto | Mitigação Planejada |
|---|---|---|
| `GOOGLE_BASE_URL` no `.env` conter `/v1beta/openai/` | `404` em chamadas nativas do `google-genai` | Normalização explícita na configuração (`Settings`) + atualização do `.env` para a raiz nativa `https://generativelanguage.googleapis.com`. |
| Vazamento de `GOOGLE_API_KEY` em URL ou logs de erro HTTP | Exposição de credencial | Enviar chave apenas via header `x-goog-api-key` (nunca query string) e aplicar `_redact_secret` em toda exceção/resposta. |
| `GOOGLE_MODEL` (`gemini-4-hydrogen`) ausente ou incompatível com `generateContent` | Falha no `check-llm` / `run-once` | `fetch_llm_models` filtra `supportedGenerationMethods` contendo `generateContent` e `preflight`/`check-llm` validam a presença no catálogo real antes de invocar. |
| Resposta Gemini em blocos (`list[dict]`) quebrar `StrOutputParser` na triagem | `TriageParseError` falso-positivo | Extrator de texto antes do parser JSON em `agent/chains.py`. |
| `exclude_active_appointment_overlap` ou `tests/conftest.py` afetar banco real | Perda de dados em `email_monitor` | Toda suíte `pytest` com banco continua exigindo `TEST_DATABASE_URL` apontando para banco descartável exclusivo. |

### Critérios de Aceite Globais
1. Nenhuma referência a modo `demo`, `simulate` ou `dry_run` reintroduzida.
2. Toda a suíte automatizada (`libs/gmail-client/tests` e `tests/`) passando com mocks HTTP/LLM e PostgreSQL descartável.
3. `.venv/bin/appointments-api check-llm` consultando o catálogo nativo Google e recebendo chamada válida à tool `ping` do modelo configurado em `GOOGLE_MODEL`.
4. `.venv/bin/appointments-api preflight` e `.venv/bin/appointments-api run-once` executando ponta a ponta com credenciais reais em `ACTION_MODE=draft`.
