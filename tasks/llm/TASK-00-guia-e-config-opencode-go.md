# TASK-LLM-00 — Guia Prático (OpenCode Go, Tools, Chains e LangGraph) + Fábrica `llm.py`

- **Status:** Concluída
- **Pré-requisitos:** [TASK-08-fabrica-e-suite-integrada.md](../tools/TASK-08-fabrica-e-suite-integrada.md) concluída
- **Índice da etapa:** [TASKS_LLM.md](../../TASKS_LLM.md)

---

## 1. Guia Conceitual e Prático para o Projeto

### 1.1. Como usar o LangChain com modelos do **OpenCode Go**
O **OpenCode Go** (assinatura mensal) e o **OpenCode Zen** (pay-as-you-go) expõem uma API **compatível com o padrão OpenAI (`/chat/completions`)** autenticada via `OPENCODE_API_KEY`:
- **Base URL OpenCode Go:** `https://opencode.ai/zen/go/v1` (catálogo de modelos em `GET https://opencode.ai/zen/go/v1/models`).
- **Base URL OpenCode Zen:** `https://opencode.ai/zen/v1`.
- **Autenticação:** `Authorization: Bearer $OPENCODE_API_KEY`.

Como o pacote `langchain-openai` (`1.7.4`, já instalado no `.venv`) aceita qualquer servidor compatível com OpenAI via `base_url`, conectamos sem precisar de pacote extra:

```python
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    model="glm-5",                         # ou outro modelo do catalogo OpenCode Go (ex: kimi-k2.5)
    base_url="https://opencode.ai/zen/go/v1",
    api_key=settings.opencode_api_key,
    temperature=0,
    timeout=60,
)

resposta = llm.invoke("Responda apenas OK.")
print(resposta.content)
```

> **Importante:** alguns provedores/modelos aceitam o ID curto (`glm-5`, `kimi-k2.5`) enquanto roteadores externos usam prefixo (`opencode-go/...`). Por isso deixaremos `OPENCODE_BASE_URL` e `OPENCODE_MODEL` configuráveis no `.env`, além de um comando `check-llm` que consulta `/models` na sua conta antes de rodar o monitor.

---

### 1.2. Como chamar e usar as nossas Tools (`build_scheduling_tools`)
Nós já construímos as 7 tools em [tools.py](../../src/email_monitor/agent/tools.py) usando `ToolContext` + `BaseModel`. Para conectá-las ao LLM no LangChain existem duas formas (a manual para entender o mecanismo e a automática via LangGraph):

1. **Vinculando as tools ao modelo (`bind_tools`):**
   ```python
   tools = build_scheduling_tools(ctx)
   llm_with_tools = llm.bind_tools(tools)

   ai_msg = llm_with_tools.invoke([
       SystemMessage(content="Voce e um assistente de agendamentos..."),
       HumanMessage(content="Quero marcar consulta para 2026-12-21 as 14h."),
   ])
   ```
   O LangChain envia os schemas Pydantic (`BaseModel`) das 7 tools para o OpenCode Go. O modelo **não executa** nada sozinho; ele responde um `AIMessage` contendo `ai_msg.tool_calls`, por exemplo:
   ```python
   [{"id": "call_123", "name": "find_client_by_email", "args": {}}]
   ```

2. **Executando a tool solicitada e devolvendo a observação (`ToolMessage`):**
   ```python
   from langchain_core.messages import ToolMessage

   tools_by_name = {t.name: t for t in tools}
   for tc in ai_msg.tool_calls:
       selected = tools_by_name[tc["name"]]
       output = selected.invoke(tc["args"])  # chama a API FastAPI via ctx.api_client!
       messages.append(ToolMessage(content=str(output), tool_call_id=tc["id"]))
   ```
   Depois enviamos `messages` novamente para `llm_with_tools.invoke(messages)` até o modelo responder sem `tool_calls`.
   - **Segurança integrada:** nosso `_handle_tool_error` devolve erros normais (ex.: conflito `409` com sugestões livres) como texto para o modelo se corrigir, mas **sempre propaga `PromptInjectionToolError`** para abortarmos o fluxo imediatamente.

---

### 1.3. Como criar e usar Chains (LCEL)
Uma **Chain** no LangChain usa **LCEL (*LangChain Expression Language*)** com o operador pipe `|`, encadeando etapas previsíveis sem loop:

```text
PromptTemplate  |  ChatModel (OpenCode Go)  |  Parser (Pydantic ou texto)
```

**Exemplo real para o nosso projeto (Chain de Triagem):**
```python
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

class EmailTriage(BaseModel):
    is_appointment_related: bool
    intent: str  # book | reschedule | cancel | inquiry | not_appointment
    reason: str

prompt = ChatPromptTemplate.from_messages([
    ("system", "Classifique se o e-mail trata de agendamento de consulta."),
    ("human", "Assunto: {subject}\n\nCorpo:\n{body}"),
])

triage_chain = prompt | llm.with_structured_output(EmailTriage)
resultado = triage_chain.invoke({"subject": mail.subject, "body": mail.body_text})
```
- **Quando usar Chain:** tarefas lineares de 1 única ida ao LLM (classificar e-mail, resumir texto, formatar resposta final).

---

### 1.4. LangGraph seria útil neste projeto?
**Sim — e ele já está instalado no `.venv` (`langgraph==1.2.25`), servindo inclusive de motor interno do `langchain.agents.create_agent`!**

| Critério | Apenas Chain (`prompt \| llm`) | LangGraph (`StateGraph`) |
|---|---|---|
| Passos fixos (ex.: classificar e-mail) | Ideal (simples e rápido) | Desnecessário se for só 1 passo |
| Uso cíclico de várias tools (`find` → `register` → `list_slots` → `book`) | Não suporta loop dinâmico nativamente | **Ideal:** gerencia ciclo `agent ↔ tools` |
| Auto-correção após erro `409` da API | Difícil sem `while` manual | **Nativo:** `ToolMessage` volta ao nó do agente |
| Desvio imediato em `PromptInjectionToolError` | Exige `try/except` manual fora | **Elegante:** aresta condicional para nó `security_abort` |
| Limite de chamadas / anti-loop | Manual | **Nativo:** `recursion_limit` |
| Evolução futura (aprovação humana antes de enviar) | Difícil | **Nativo:** `interrupt_before` / checkpoints |

**Decisão recomendada:** arquitetura híbrida enxuta:
1. **Chain LCEL** (`triage_chain`) para classificar barato/rápido se o e-mail é de consulta;
2. **Grafo LangGraph** (`StateGraph`) para conduzir o loop `agent ↔ tools` com `build_scheduling_tools(ctx)`, desvio imediato para `security_abort` em *prompt injection* e geração da resposta final estruturada.

---

## 2. Escopo Implementável da TASK-LLM-00

### Arquivos Alvo
- **Alterar:** `.env.example`, `.env`, `src/email_monitor/config.py`
- **Criar:** `src/email_monitor/agent/llm.py`
- **Alterar:** `src/email_monitor/agent/__init__.py`
- **Criar:** `tests/test_llm_factory.py`

### Especificação Técnica
1. **Configurações (`config.py`, `.env.example`, `.env`):**
   - `opencode_api_key: str = ""` (`OPENCODE_API_KEY`)
   - `opencode_base_url: str = "https://opencode.ai/zen/go/v1"` (`OPENCODE_BASE_URL`)
   - `opencode_model: str = "glm-5"` (`OPENCODE_MODEL`)
   - `llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)`
   - `llm_timeout_seconds: float = Field(default=60.0, ge=5.0)`
   - `llm_max_iterations: int = Field(default=8, ge=2, le=20)`
   - Método `validate_llm_credentials(self) -> None` exigindo `OPENCODE_API_KEY` quando não estiver usando modelo fake.
2. **Fábrica e descoberta de modelos (`src/email_monitor/agent/llm.py`):**
   - `build_chat_model(settings: Settings) -> ChatOpenAI`: valida credenciais e retorna `ChatOpenAI(model=settings.opencode_model, base_url=settings.opencode_base_url, api_key=settings.opencode_api_key, temperature=settings.llm_temperature, timeout=settings.llm_timeout_seconds)`.
   - `fetch_opencode_models(settings: Settings, *, http_client: httpx.Client | None = None) -> list[str]`: consulta `GET {opencode_base_url}/models` com Bearer token para listar os IDs ativos da conta.
   - Zero dependência de banco de dados (respeitando a fronteira da camada `agent/`).

### Critérios de Aceite & Testes (`tests/test_llm_factory.py`)
- `test_build_chat_model_requires_api_key`: falha com erro claro quando `OPENCODE_API_KEY` está vazia.
- `test_build_chat_model_configures_opencode_go_base_url_and_bind_tools`: instancia `ChatOpenAI` com `https://opencode.ai/zen/go/v1` e valida `.bind_tools(tools)`.
- `test_fetch_opencode_models_parses_catalog_with_mock_transport`: usa `httpx.MockTransport` simulando `/models` e retorna lista ordenada de IDs.

### Validação & Rollback
- **Validação:** `.venv/bin/pytest -v tests/test_llm_factory.py`
- **Rollback:** reverter `config.py`/`.env.example` e remover `llm.py` e `test_llm_factory.py`.
