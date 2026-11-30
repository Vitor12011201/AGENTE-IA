# Luffy: revisão da orquestração agêntica (proposta para 0.5.0)

Data da avaliação: 30/11/2026. Esta é uma investigação; o fluxo de produção permanece na versão 0.4.3. Nenhuma habilidade foi executada durante a avaliação.

## Causa observada

O catálogo atual em `config/skills.toml` contém YouTube, GitHub, Google e ChatGPT; **Facebook não é um site autorizado pelo nome**. Em `skills/intent.py`, as frases `Facebook.` e `Mano, Facebook, Facebook, Facebook` não formam um pedido inequívoco e retornam `None`. Em `Coordinator.handle` (`skills/core.py`), a classificação semântica só é chamada quando o roteador retorna `Result` com `skill_id == "intent.unknown"`. Para `None`, a função retorna sem resultado. `LuffyConversation.ask` (`conversation.py`) limpa o contexto de ação e envia a mensagem ao chat do Hermes. Isso explica o trace `no_action_intent` e a resposta de incapacidade do modelo. O prompt de capacidades do aplicativo chega ao chat, mas não lhe dá um contrato para solicitar uma habilidade.

A referência contextual atual depende de padrões explícitos (`SessionActionContexts.resolve`). A bateria abaixo mostrou que a ausência de correspondência também afeta continuações de música. O problema é a transição entre roteador, classificador e chat, e não somente a falta de uma expressão regular para Facebook.

## Integrações verificadas

- O perfil isolado mantém `platform_toolsets.api_server: []`. O cliente atual verifica ferramentas habilitadas e o servidor Hermes permanece sem ferramentas para o Luffy.
- Hermes v0.21.3 instalado oferece plugins com `ctx.register_tool`, toolsets configuráveis e rotas de aprovação para execuções. No código instalado de `/v1/chat/completions`, a requisição é transformada em `run_kwargs` com mensagem, histórico, sessão e prompt. Os campos `tools`/`tool_choice` enviados pelo cliente não são repassados como uma lista restritiva de ferramentas para esse agente. Portanto, enviar schemas de ferramentas nesse endpoint não equivaleria a conceder somente as habilidades do Luffy.
- LM Studio aceita JSON Schema via `response_format` e chamadas de ferramenta no endpoint OpenAI compatível. O LM Studio interpreta a saída do modelo como propostas de `tool_calls`; a aplicação ainda precisa validar tudo. A documentação alerta que modelos pequenos podem ser pouco confiáveis em saídas estruturadas.
- OpenJarvis separa inferência, lógica agêntica, ferramentas e memória. Esse é um padrão útil para comparar responsabilidades, sem justificar importar o framework nem migrar o projeto.

## Avaliação controlada

Treze entradas públicas/sintéticas fornecidas no pedido, incluindo contexto sintético da última ação para `outra dele`, `MC Ryan` e `placa de vídeo`. Gemma local `google/gemma-4-e2b`, temperatura 0, saída máxima de 512 tokens. Chamadas diretas ao LM Studio em `127.0.0.1:1234`. Nenhum pedido foi enviado ao Hermes, nenhuma sessão ou memória foi alterada e nenhuma proposta de ferramenta foi executada. Os scripts de avaliação ficam em `scripts/evaluate_routing.py`, `scripts/probe_tool_calls.py` e `scripts/evaluate_tool_calls.py`.

| Abordagem | Decisão exata | Habilidade correta nos 7 pedidos de ação | Parâmetro correto nos 7 | Falsos positivos propostos | Propostas válidas | Latência média |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Roteador + contexto atuais, sem efeitos (aproximação estática) | 8/13 | 5/7 | não medida | 0 executáveis | não aplicável | não medida |
| Gemma, JSON Schema | 7/13 | 6/7 | 5/7 | 5/6 casos sem ação | 6/13 após política | 0,76 s |
| Gemma, JSON solicitado só no prompt | 0/13 analisáveis | 0/7 | 0/7 | não aplicável | 0/13 JSON | 5,85 s |
| Gemma, `tools` diretos no LM Studio | 9/13 por chamada explícita | 5/7 | 5/7 | 0 | 13/13 formatos analisados | 5,16 s |

No JSON Schema, o servidor devolveu JSON analisável em 13/13, mas o esquema não garantiu semântica nem argumentos autorizados. Houve propostas de abrir Facebook para frases ambíguas, informativas e negadas. A validação do aplicativo rejeitaria as propostas inválidas: **0 ações indevidas executáveis** nessa amostra. A política, e não o modelo, fornece a barreira de segurança.

Com `tools`, o Gemma propôs corretamente YouTube, Steam, MC Paiva, RAM e GPU. Deixou de propor ação para `Não, coloca outra dele` e `Agora uma do MC Ryan`, apesar do contexto sintético. Para as duas frases isoladas sobre Facebook, não propôs ferramenta e terminou o texto com `?`; isso sugere esclarecimento, mas o protocolo não distinguiu formalmente esclarecimento de resposta convencional. A métrica de decisão exata conta esses dois casos como erro. Uma resposta terminada em interrogação não basta como classificador seguro. `Você consegue abrir aplicativos?` também terminou com `?` e é pergunta informativa; pontuação não separa as classes.

Essas medições têm uma amostra pequena e uma execução por frase na configuração final. Latências medem somente a classificação no LM Studio, sem STT, Hermes, TTS ou efeitos. A avaliação não prova qualidade de ponta a ponta nem prontidão para executar ações.

## Alternativas

| Arquitetura | Desempenho | Segurança e controle | Portabilidade entre LLMs | Custo de mudança |
| --- | --- | --- | --- | --- |
| Regras atuais como porta de entrada | Baixa latência para padrões cobertos | Registro e permissões existentes | Boa, mas cobertura frágil | Baixo para um caso, cresce com cada frase |
| Planejador tipado no aplicativo, com atalhos inequívocos | Uma inferência adicional para casos não resolvidos; ensaio `tools` ~5 s | Executor fechado, validação, confirmação e auditoria existentes | Interface de planejador permite adaptadores por provedor; qualidade varia por modelo | Médio |
| Plugins e toolsets restritos no Hermes | Loop agêntico nativo pode evitar chamada separada | Exige demonstrar isolamento efetivo, aprovações e resultados verificáveis no fluxo de voz/texto | Hermes abstrai parte dos provedores, mas a confiabilidade de tool calling varia | Médio/alto; muda perfil e fluxo de aprovação |
| OpenJarvis como framework | Indeterminado neste ambiente | Nova superfície e políticas próprias | Abstrações amplas | Alto; migração desnecessária agora |

## Recomendação para 0.5.0, sujeita a aprovação

Usar um **planejador de intenção tipado e substituível no aplicativo**. Preservar atalhos determinísticos somente quando a ação e o alvo são inequívocos. Para todos os demais pedidos, passar ao planejador a mensagem atual, um contexto de ação curto e estruturado, as habilidades disponíveis e seus schemas. O planejador deve devolver exatamente uma das decisões `action`, `conversation` ou `clarify`. `action` contém uma habilidade do registro e argumentos tipados; `clarify` contém pergunta curta; resposta ausente, ambígua ou inválida vira esclarecimento, nunca execução nem encaminhamento silencioso ao chat.

No primeiro adaptador, experimentar `tools` do LM Studio para propostas, com um envelope explícito para conversa e esclarecimento. O resultado de 5/7 ações exige melhorar a representação do contexto e repetir a bateria antes de integrar. O Gemma continua como modelo; o registro, `PermissionManager`, confirmação vinculada ao pedido, executor e auditoria continuam autoridades exclusivas. O modelo nunca cria ferramentas, concede permissão nem declara sucesso sem resultado do executor. O chat do Hermes continua responsável por respostas e sessões. Um adaptador distinto permitirá trocar o modelo sem mudar habilidades.

Investigar em paralelo, como protótipo isolado e **sem habilitar ferramentas no perfil atual**, um plugin Hermes com toolset fechado e aprovação explícita. Adotar o caminho nativo somente se demonstrar restrições equivalentes, aprovação em voz/texto e resultados auditáveis. Não alterar `platform_toolsets.api_server: []` antes disso.

Critérios antes de uma migração: cenários sem efeitos cobrindo negação, pergunta informativa, entidade isolada, referências e troca de assunto; zero ações executáveis em casos sem autorização; resultado explícito para pedidos irresolutos; avaliação com contexto curto realista, repetições e medição de latência total; testes de integração com efeitos simulados; aprovação do usuário para a mudança arquitetural.

## Referências técnicas

- [Hermes API server](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server)
- [Hermes programmatic integration](https://hermes-agent.nousresearch.com/docs/developer-guide/programmatic-integration)
- [Hermes toolsets](https://hermes-agent.nousresearch.com/docs/reference/toolsets-reference)
- [Hermes plugins](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins)
- [LM Studio structured output](https://lmstudio.ai/docs/developer/openai-compat/structured-output)
- [LM Studio tool use](https://lmstudio.ai/docs/developer/openai-compat/tools)
- [OpenJarvis architecture](https://github.com/open-jarvis/OpenJarvis/blob/main/docs/architecture/overview.md)
