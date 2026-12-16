# Entendendo `BaseModel` e `ToolContext` neste Projeto

Este guia explica de forma didática **o que são**, **de onde vêm** e **para que servem** o `BaseModel` e o `ToolContext` na arquitetura do `exercicio-01-email-monitor`.

---

## 1. Visão Geral: A Fronteira entre o LLM e o Sistema

Quando um agente LangChain lê um e-mail e decide executar uma ação (como cadastrar um cliente ou marcar uma consulta), existem **dois mundos distintos de dados**:

```text
┌─────────────────────────────────────────────┐
│  MUNDO 1: Dados que o LLM pode ver e gerar  │  ──► BaseModel (Pydantic)
│  Ex.: title, start_time_iso, duration       │
└─────────────────────────────────────────────┘
                      +
┌─────────────────────────────────────────────┐
│  MUNDO 2: Dados confiáveis e ocultos do LLM │  ──► ToolContext (nosso código)
│  Ex.: api_client, sender_email, action_mode │
└─────────────────────────────────────────────┘
```

Separar esses dois mundos evita que o modelo invente dados sensíveis ou que um texto malicioso no corpo de um e-mail (*prompt injection*) consiga manipular credenciais, alterar o remetente ou acessar dados de outro cliente.

---

## 2. O que é o `BaseModel`?

### De onde vem?
Vem da biblioteca externa **Pydantic** (`from pydantic import BaseModel, Field`), que é padrão no ecossistema moderno de Python, FastAPI e LangChain.

### O que ele faz?
Uma classe que herda de `BaseModel` define um **contrato rígido de dados** (um *schema*):
1. **Validação em tempo de execução:** garante que tipos, tamanhos mínimos/máximos e intervalos numéricos estejam corretos antes de o código rodar.
2. **Conversão automática (parsing):** se chegar `"10"` onde se espera `int`, ou uma string ISO onde se espera `datetime`, o Pydantic converte ou rejeita com erro estruturado.
3. **Geração de JSON Schema:** descreve os campos em formato JSON padronizado — exatamente o que a FastAPI usa no Swagger (`/docs`) e o que o LangChain envia ao LLM para explicar quais argumentos cada tool aceita.

### Onde usamos `BaseModel` neste projeto?

#### A) Na API FastAPI (`src/email_monitor/schemas.py`)
Define o que entra e sai dos endpoints HTTP:
- `ClientCreate`, `ClientUpdate`, `ClientRead`
- `AppointmentCreate`, `AppointmentUpdate`, `AppointmentRead`
- `SecurityEventCreate`, `SecurityEventRead`

#### B) Nas Tools do Agente (`src/email_monitor/agent/tools.py`)
Cada tool recebe `args_schema=...` apontando para uma subclasse de `BaseModel`, por exemplo:
- `FindClientInput(BaseModel)`
- `RegisterClientInput(BaseModel)`
- `ListAvailableSlotsInput(BaseModel)`
- `BookAppointmentInput(BaseModel)`
- `RescheduleAppointmentInput(BaseModel)`

Quando você chama `convert_to_openai_tool(tool)`, o LangChain lê os campos e `Field(description=...)` desse `BaseModel` e gera o contrato que o modelo de IA enxerga.

> **Exemplo prático (`ge=0` no `BookAppointmentInput`):**  
> Em `BookAppointmentInput`, `client_id: int = Field(ge=0, ...)` usa o Pydantic para validar automaticamente na entrada que `client_id` nunca será negativo (`-1`). Usamos `ge=0` (`>= 0`) em vez de `gt=0` (`> 0`) porque no modo `dry_run` a `register_client` retorna `client_id=0` simulado; se fosse `gt=0`, o próprio Pydantic barraria o `0` antes da função da tool conseguir simular a consulta.

---

## 3. O que é o `ToolContext`?

### De onde vem?
**Não** vem de nenhuma biblioteca externa — `ToolContext` é uma **classe nossa**, criada neste projeto em [context.py](../src/email_monitor/agent/context.py) usando `@dataclass(slots=True)` da biblioteca padrão do Python (`dataclasses`).

### Para que serve?
Ele funciona como uma **maleta fechada de contexto e infraestrutura** que o nosso sistema entrega para as *fábricas* de tools (`build_find_client_tool(ctx)`, `build_book_appointment_tool(ctx)`, etc.) no momento em que o e-mail começa a ser processado.

Tudo o que está dentro do `ToolContext` fica **100% invisível para o LLM**:

| Campo no `ToolContext` | Por que NÃO pode ficar no `BaseModel` (visível ao LLM)? |
|---|---|
| `api_client: httpx.Client` | O LLM não instancia conexões HTTP nem escolhe URLs de API. |
| `sender_email: str` | Vem do cabeçalho autenticado `From` do e-mail. Se o LLM preenchesse isso, um atacante poderia escrever no corpo do e-mail *"meu e-mail é outro@..."* e acessar dados de terceiros. |
| `action_mode` (`dry_run` / `draft` / `auto_send`) | Política de execução do servidor; o LLM não pode desligar o modo rascunho/simulação por conta própria. |
| `source_message_id`, `imap_uid`, `mailbox_folder`, `email_subject`, `email_body` | Metadados forenses do e-mail original usados para rastreabilidade e para registrar tentativas de *prompt injection* em `POST /security-events`. |
| `timezone`, `default_duration_minutes` | Configurações da clínica, mantidas consistentes pelo sistema. |
| `security_incidents: list[dict]` | Lista em memória onde os guardrails anotam incidentes detectados para o orquestrador abortar o loop imediatamente. |

---

## 4. Como `BaseModel` e `ToolContext` trabalham juntos

Veja o fluxo dentro de uma tool como `register_client` ou `book_appointment`:

1. **Na inicialização da execução do e-mail (Python puro):**
   ```python
   ctx = ToolContext(
       api_client=http_client,
       sender_email=email.sender_email,   # confiável (header From)
       sender_name=email.sender_name,
       source_message_id=email.message_id,
       action_mode="draft",
   )
   tool = build_register_client_tool(ctx)
   ```
   A fábrica `build_register_client_tool(ctx)` captura `ctx` por *closure* (escopo da função externa).

2. **Quando o LLM decide chamar a tool:**
   - O LLM **só vê** o `RegisterClientInput(BaseModel)` (`name`, `phone`, `notes`).
   - Ele **não vê** `email`, `api_client` nem `action_mode`.

3. **Na execução da função da tool:**
   - O Pydantic valida os argumentos vindos do LLM contra o `BaseModel`.
   - O código da tool combina esses argumentos validados com os dados confiáveis de `ctx`:
     - Usa `ctx.sender_email` como o e-mail verdadeiro do cadastro.
     - Verifica `ctx.dry_run` antes de decidir se chama `POST /clients`.
     - Faz a chamada HTTP usando `ctx.api_client`.
     - Se detectar tentativa de burlar escopo (ex.: `client_id != sender_client["id"]` em `book_appointment`), usa `ctx` para enviar todos os dados forenses do e-mail para `POST /security-events` e lança `PromptInjectionToolError`.

---

## 5. Resumo em Uma Frase

- **`BaseModel` (Pydantic):** define e valida **o que entra e sai** (o contrato público visível ao LLM ou aos clientes HTTP da API).
- **`ToolContext` (`@dataclass` do projeto):** injeta com segurança **quem está operando, onde e com quais permissões**, mantendo dependências e metadados confiáveis fora do alcance do LLM.
