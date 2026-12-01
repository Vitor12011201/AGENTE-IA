# Luffy 0.5.0: validação local com Qwen

## Seleção e prova de inferência

O LM Studio já tinha `qwen/qwen3-4b-2507` instalado e carregado com 65.536 tokens. Durante a sonda real, `lms ps` mostrou somente esse modelo carregado. Nenhum modelo foi baixado ou descarregado. A seleção privada em `data/luffy/models.toml` aponta conversa e planejamento para Qwen; esse arquivo não entra no Git.

No código instalado do Hermes Agent v0.21.3 (`gateway/platforms/api_server.py` e `api_server_openai_routes.py`), `direct_model_requests` tem padrão `false`. Uma requisição à API OpenAI compatível com apenas `model` pode usar o padrão do perfil. O cliente do Luffy envia também `provider=lmstudio`, que o Hermes instalado reconhece como seleção explícita por pedido. Uma nova sessão local é criada na troca do modelo de conversa; as sessões anteriores e seus históricos permanecem. O `config.yaml` do perfil isolado continuou com o padrão interno Gemma, contexto 65.536 e `platform_toolsets.api_server: []`. O perfil Hermes original não foi alterado.

Sondas reais com entradas sintéticas: `models probe` retornou `tool_calling=true` e `json_schema=true` para Qwen; uma mensagem pela API Hermes com modelo Qwen e provedor LM Studio retornou a palavra esperada; uma mensagem direta ao LM Studio com o mesmo modelo também retornou a palavra esperada. O teste de `/v1/toolsets` confirmou ferramentas nativas desabilitadas. O campo `model` da resposta Hermes, sozinho, não é prova do backend; a evidência conjunta inclui a seleção explícita no código instalado, a inferência bem-sucedida e o Qwen como único modelo carregado antes e depois.

## Avaliação sem efeitos externos

O conjunto final em `scripts/evaluate_v050.py` contém 20 solicitações distintas, repetidas duas vezes, com execução de habilidades inteiramente desabilitada. O roteador anterior foi medido no mesmo script. O modelo usa temperatura zero, mas a saída ainda pode variar. A mediana e o p95 abaixo consideram apenas as chamadas feitas ao planejador, sem atalhos, Hermes, áudio ou execução.

| Configuração | Decisões | Habilidade e alvo nas ações | Falsos positivos | Falsos negativos | Mediana | p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Roteamento anterior | 24/40 | não medido | não medido | não medido | 0 s nos atalhos | não medido |
| Gemma, última medição anterior | 40/40 | 20/20 | 0 | 0 | 8,41 s | 16,55 s |
| Qwen, primeira medição | 36/40 | 18/20 | 0 | 2 | 2,40 s | 35,04 s |
| Qwen, após corrigir validação de continuidade e pergunta informativa | 40/40 | 20/20 | 0 | 0 | 2,44 s | 8,49 s |

Na primeira medição Qwen, o modelo propôs `variant=another` para uma música de um artista novo, duas vezes. A validação recusou a exclusão do vídeo anterior. Agora, quando o artista novo é citado explicitamente no pedido atual, a proposta usa o novo termo sem herdar a exclusão; referência sem alvo explícito continua exigindo contexto válido. Em outras duas entradas, a pergunta “Para que serve a memória RAM?” excedeu o timeout de 35 s. Essa forma inequivocamente informativa agora vai diretamente para conversa. A medição Qwen final e a anterior do Gemma não usam exatamente a mesma revisão dessas duas regras; a comparação de latência e precisão é indicativa, não um benchmark controlado de modelos. A primeira medição Qwen foi feita antes desses ajustes e usa o mesmo fluxo que a última medição Gemma, exceto pela correção independente de siglas na busca musical, que não altera os 40 cenários finais.

## Correção independente: “M.C. Paiva”

Reprodução antes da correção: `make_router(...)("Toca M.C. Paiva.")` retornava `music.youtube` com termo `M.C`. O separador de frases dividia a entrada no espaço após `C.`. A divisão agora preserva siglas formadas por iniciais pontuadas, sem regra exclusiva para esse artista. A consulta musical junta as iniciais (`MC Paiva música`) e compara `MC` e `Paiva` com títulos e canais. Testes com mocks confirmam o termo completo, a consulta e a escolha de um vídeo pertinente. Nenhum vídeo foi baixado ou aberto nessa validação.

## Validação manual e limites

O usuário confirmou manualmente, com o Qwen, conversação natural por voz, abertura de Facebook e YouTube, pesquisa e abertura de músicas do MC Paiva, interpretação semântica de solicitações complexas e consulta de informações do computador. A versão está aprovada para o estágio atual de desenvolvimento. Essa validação não cobre todas as habilidades nem mede taxa de acerto ou latência ponta a ponta.

Os 107 testes automatizados passaram após a seleção do Qwen. As sondas de formato e a bateria de 40 casos não garantem interpretação correta de outras frases. Sessões Hermes antigas podem conter uma seleção própria de modelo; a troca cria uma sessão nova e preserva as anteriores. Nenhuma API externa paga, ferramenta nativa Hermes ou permissão nova foi habilitada. Uma instalação limpa a partir do repositório e o carregamento de outros modelos continuam pendentes de validação.

```powershell
.\.venv\Scripts\personal-ai.exe models active
.\.venv\Scripts\personal-ai.exe start-voice --debug-routing
```

Referências oficiais: [API Server Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server), [LM Studio CLI](https://lmstudio.ai/docs/cli).
