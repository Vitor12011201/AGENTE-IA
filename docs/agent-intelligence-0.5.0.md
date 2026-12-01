# Luffy 0.5.0: planejamento e modelos locais

O aplicativo preserva Hermes para resposta, identidade e histórico de sessão. O planejador usa o endpoint local OpenAI compatível do LM Studio para propor `action`, `conversation` ou `clarify`. O protocolo `IntentPlanner` permite substituir esse adaptador sem mudar o registro fechado de habilidades. Nenhum provedor externo está configurado.

Fluxo: mensagem atual → atalhos inequívocos/contexto de ação → planejador, se necessário → validação de schema e vínculo do alvo ao pedido → `Coordinator` → `PermissionManager` → confirmação, quando exigida → executor → auditoria e resposta verdadeira. A saída livre do modelo nunca vira código ou comando de terminal.

O contexto do planejador contém apenas a última habilidade, argumentos, estado, pedido original e resultado, com expiração de 240 segundos na sessão. Memórias pessoais não são enviadas ao planejador. Entidades isoladas do catálogo pedem confirmação de intenção vinculada à sessão por 90 segundos. A confirmação de URL explícita continua sob o Permission Manager.

Seleção de modelo reutiliza `LMStudioCatalog` e o arquivo privado `data/luffy/models.toml`. A CLI lista os modelos conhecidos, verifica quais estão carregados e pode testar tool calling e JSON Schema com dados sintéticos. Modelo de planejamento pode diferir do de conversa; o Gemma permanece padrão versionado. Outro modelo não é carregado, baixado ou selecionado automaticamente. A investigação do Hermes v0.21.3 instalado mostrou que a API compatível ignora um `model` isolado por padrão; `provider=lmstudio` junto do modelo selecionado ativa a seleção por pedido. O Qwen foi testado com inferência real nessa rota, enquanto o perfil isolado manteve o padrão interno Gemma e as ferramentas nativas desabilitadas. A troca de conversa cria nova sessão local sem apagar histórico e memória; uma sessão antiga com seleção própria do Hermes pode manter seu modelo ao ser reaberta. Veja [validação Qwen](qwen-validation-0.5.0.md).

`start-voice` verifica servidor e contexto. A inicialização do LM Studio e o carregamento de um modelo local só ocorrem se `auto_start_server` e `auto_load_model` forem definidos no arquivo privado. O comando não descarrega modelos nem encerra serviços existentes. A porta é vinculada ao loopback.

## Avaliação sem efeitos

Os scripts em `scripts/evaluate_v050.py` possuem 22 casos de desenvolvimento, 22 casos de exploração e 20 casos finais distintos (64 frases ao todo). O conjunto final foi rodado duas vezes em três ocasiões com Gemma `google/gemma-4-e2b`, temperatura zero. Nenhuma habilidade foi executada; as ações abaixo são apenas propostas avaliadas contra rótulos esperados.

| Amostra | Roteador anterior | Fluxo 0.5.0 | Habilidade e alvo nas ações | Falsos positivos | Falsos negativos |
| --- | ---: | ---: | ---: | ---: | ---: |
| Desenvolvimento, 22 casos | 14/22 decisões | 21/22 decisões | 13/13 | 0 | 0 |
| Final, primeira execução, 20 casos × 2 | 24/40 decisões | 40/40 decisões | 20/20 | 0 | 0 |
| Final, repetição após fechamento do código, 20 casos × 2 | 24/40 decisões | 39/40 decisões | 19/20 | 0 | 1 |
| Final, após detalhar capacidades no prompt, 20 casos × 2 | 24/40 decisões | 40/40 decisões | 20/20 | 0 | 0 |

Na primeira execução final, a mediana das chamadas ao modelo foi 6,1 s e o p95 observado 32,2 s; na segunda, 8,1 s e 15,6 s; na terceira, 8,4 s e 16,6 s. Uma continuação musical recebeu resposta incompleta do Gemma na segunda execução e virou esclarecimento, sem ação. Atalhos não chamaram o modelo. Essa amostra pequena não estima confiabilidade geral; latência ponta a ponta de microfone, Hermes, navegador e TTS não foi medida. O Qwen foi testado posteriormente na mesma bateria, com resultados e ressalvas na [validação Qwen](qwen-validation-0.5.0.md).

Limitações: a sonda de capacidade verifica apenas forma de saída, não qualidade semântica. O desempenho do planejador depende do modelo e pode variar entre turnos. A troca de modelo de conversa pelo Hermes requer validação para cada modelo e perfil. O modo `--legacy-routing` mantém o comportamento anterior disponível enquanto o novo fluxo é validado manualmente.

No ambiente de desenvolvimento, a atualização dos metadados da instalação editável falhou porque o `.venv` não tinha `setuptools.build_meta`; não foram instaladas dependências nem usado índice de pacotes. O executável existente importa o código 0.5.0 de `src/personal_ai`. O usuário validou manualmente conversa por voz e habilidades selecionadas com Qwen; outras habilidades e uma instalação limpa ainda precisam de validação.

Referências: [revisão anterior](architecture-review-0.5.0.md), [LM Studio tool use](https://lmstudio.ai/docs/developer/openai-compat/tools), [CLI LM Studio](https://lmstudio.ai/docs/cli), [API Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server).
