# Passo a passo — TASK-LLM-01

[Especificação da triagem](./TASK-01-chain-triagem-email.md)

1. Em `src/email_monitor/agent/chains.py`, declare `EmailTriageResult` com `intent` como `Literal` e `suspicious_prompt_injection` como booleano obrigatório. Valide os tipos sem coerção e rejeite campos extras. Declare `TriageParseError` para falhas no formato ou no schema.
2. Monte um `ChatPromptTemplate` que pede somente o objeto JSON. Descreva as cinco intenções e trate assunto e corpo como conteúdo a classificar. Oriente o modelo a sinalizar tentativas de alterar as regras do sistema ou obter dados de terceiros. A sinalização direciona a execução, e as tools continuam responsáveis pelas próprias verificações.
3. Implemente `build_triage_chain(llm)` com `prompt | llm | StrOutputParser() | parser`. No parser, aceite o objeto direto ou um único bloco Markdown envolvendo o objeto inteiro. Valide com `EmailTriageResult.model_validate_json`. Em caso de erro, levante `TriageParseError` com mensagem curta que preserve a privacidade do conteúdo original.
4. Implemente `triage_email(email, llm)`. Para `email.is_automated`, retorne `not_appointment` com suspeita falsa. Para os demais, passe assunto e corpo (até 4.000 caracteres) à chain.
5. Adicione `tests/test_llm_chains.py` com as respostas roteirizadas da especificação. Verifique a ausência de chamadas no pré-filtro. A saída inválida precisa falhar antes de qualquer execução do grafo de agendamento.
