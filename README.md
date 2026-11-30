# Luffy — Personal AI Assistant 0.4.3

Luffy e um assistente pessoal local com chat textual, voz manual, identidade, memoria persistente e habilidades autorizadas para tarefas no Windows. Hermes Agent executa a conversa, LM Studio serve o modelo e o audio e processado localmente. As habilidades sao executadas por codigo controlado pelo aplicativo, sem habilitar ferramentas nativas do Hermes.

## Requisitos

- Windows com PowerShell (desenvolvimento testado); a camada Python tambem detecta outros sistemas.
- Python 3.11 ou superior, Git, Hermes Agent, LM Studio e CLI `lms` no PATH.
- Modelo local com pelo menos 64.000 tokens de contexto ativo. O padrao procura `gemma-4-e2b` ja instalado; nenhum modelo e baixado automaticamente.
- Servidor do LM Studio ligado somente em `127.0.0.1:1234`.

Consulte [Hermes Agent](https://github.com/NousResearch/hermes-agent) e [LM Studio CLI](https://lmstudio.ai/docs/cli) para instalar dependencias ausentes. O preparo deste repositorio nunca instala essas ferramentas nem baixa modelos.

## Inicio rapido

No PowerShell, na pasta do projeto:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
personal-ai doctor
personal-ai prepare
personal-ai serve
```

Em outro terminal com o mesmo ambiente virtual:

```powershell
personal-ai integration
personal-ai chat
```

Para executar sem instalar o pacote, defina `$env:PYTHONPATH = '.\src'` e use `python -m personal_ai doctor` ou `python -m personal_ai prepare`. Os wrappers `scripts\doctor.ps1` e `scripts\prepare.ps1` fazem isso. `serve` fica em primeiro plano e para com Ctrl+C.

## Configuracao e arquitetura

- `config/default.toml`: URL do LM Studio, preferencia ou ID exato do modelo, contexto e porta da API Hermes. Ajuste `model_id` para escolher outro modelo local; confirme o contexto ativo com `lms ps`.
- `src/personal_ai/models.py`: lista modelos pela API `/v1/models` do LM Studio e le o contexto ativo da CLI `lms ps`. Um identificador ambiguo ou contexto desconhecido impede o preparo.
- `src/personal_ai/prepare.py`: cria o perfil privado em `data/hermes/profiles/personal-ai` sem copiar credenciais do perfil original. Gera uma chave API local e preserva os arquivos se executado de novo. Se o arquivo gerado `config.yaml` divergir, interrompe para revisao.
- `src/personal_ai/hermes.py`: envia mensagens ao endpoint `/v1/chat/completions` oficial do Hermes, inclusive a identidade como mensagem de sistema e o ID da sessao no cabecalho.
- `src/personal_ai/identity.py`, `memory.py`, `sessions.py` e `conversation.py`: identidade, memorias declaradas, registro de sessoes e fluxo compartilhado por texto e voz.
- `data/`: perfil Hermes, modelos de voz e dados privados. Ignorado pelo Git.

O modelo e configurado como provedor `lmstudio` no perfil. A identidade padrao do Luffy esta em `config/identity.md`, e a personalizacao privada opcional fica em `data/luffy/identity.md`. O `SOUL.md` existente do perfil isolado permanece intacto; o Hermes adiciona a identidade enviada pelo aplicativo ao seu prompt de sistema. O contexto configurado deve refletir o contexto real carregado. A versao Hermes inspecionada (v0.21.3) exige 64.000 tokens. Um contexto menor e recusado; nao ha ajuste automatico para contornar a exigencia.

O servidor API do Hermes usa a porta local 8765 e exige chave criada em `data/hermes/profiles/personal-ai/.env`. O perfil tem `platform_toolsets.api_server: []`. Antes de iniciar chat ou voz, o aplicativo consulta `/v1/toolsets` e recusa a conversa se alguma ferramenta estiver habilitada. Nao adicione ferramentas enquanto o cliente nao implementar e testar aprovacoes.

## Diagnostico e testes

```powershell
personal-ai doctor
python -m pytest -q
personal-ai integration
```

Se `pytest` ainda nao estiver instalado, os mesmos testes de mock tambem rodam sem dependencias com `$env:PYTHONPATH = '.\src'; python -m unittest discover -s tests -v`. `integration` faz uma requisicao real e exige o gateway do perfil ja iniciado com `personal-ai serve`. Nao e simulado nos testes automatizados. Se o ambiente nao estiver disponivel, o comando falha e informa o erro.

## Privacidade e limites

`data/`, `.env`, logs, audio e arquivos de modelo estao ignorados pelo Git. Verifique a raiz do Git antes de qualquer publicacao. Nao ha escuta continua, GUI, automacao irrestrita ou servicos pagos nesta versao. Evite executar dois processos Hermes no mesmo perfil ao mesmo tempo.

Antes de preparar arquivos para um commit, confira `git rev-parse --show-toplevel`: a raiz deve ser a pasta clonada do Luffy. Dados pessoais, perfis locais, modelos e ambientes virtuais ficam fora do repositorio. Nao inclua arquivos desses diretorios manualmente com `git add -f`.

## Referencias da integracao

- [Integracao programatica Hermes](https://hermes-agent.nousresearch.com/docs/developer-guide/programmatic-integration)
- [Servidor API Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server)
- [Perfis Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)
- [Provedores locais Hermes](https://hermes-agent.nousresearch.com/docs/integrations/providers)
- [LM Studio CLI](https://lmstudio.ai/docs/cli)

## Voz local opcional

O modo de voz usa `sounddevice` para entrada e saida, `faster-whisper` com CPU/INT8 para STT e `piper-tts` para TTS. Esses pacotes nao sao importados pelo chat textual. O comando `voice` so inicia quando os modelos locais ja existem. A gravacao fica em memoria e dura no maximo 30 segundos; Enter encerra antes. O microfone fecha antes da inferencia e da reproducao. `X-Hermes-Session-Id` continua a conversa atual, inclusive apos reiniciar o aplicativo.

**Instalacao opcional, apenas com autorizacao para baixar pacotes:** crie e ative `.venv` como acima, depois execute `python -m pip install -e ".[voice]"`. Neste computador com Python 3.14.4, sounddevice 0.5.6, Faster-Whisper 1.2.1, NumPy 2.5.5, CTranslate2 4.9.1 e ONNX Runtime 1.32.0 foram importados e os modelos locais carregados. O motor Piper e GPL-3.0-or-later; confira as implicacoes dessa dependencia antes de distribuir um aplicativo empacotado.

**Modelos escolhidos (baixar manualmente apos avaliar origem, tamanho e licenca):**

| Recurso | Origem | Tamanho aproximado | Licenca informada | Destino |
| --- | --- | --- | --- | --- |
| STT `Systran/faster-whisper-base`, multilingue | [Hugging Face](https://huggingface.co/Systran/faster-whisper-base/tree/main) | 148 MB | MIT | `data/voice-models/stt/base/` |
| Voz `pt_BR-faber-medium` | [Hugging Face](https://huggingface.co/rhasspy/piper-voices/tree/main/pt/pt_BR/faber/medium) | 63,3 MB | dataset CC0; confira o [MODEL_CARD](https://huggingface.co/rhasspy/piper-voices/blob/main/pt/pt_BR/faber/medium/MODEL_CARD) | `data/voice-models/tts/` |

Copie do repositorio STT `config.json`, `model.bin`, `tokenizer.json` e `vocabulary.txt`. Copie do repositorio da voz `pt_BR-faber-medium.onnx` e `pt_BR-faber-medium.onnx.json`. `personal-ai voice-resources` mostra os locais esperados. O aplicativo nao baixa modelos durante uma conversa. Os nomes, dispositivos, velocidade e duracao podem ser ajustados em `config/default.toml`.

```powershell
personal-ai audio-devices
personal-ai voice-doctor
personal-ai voice-resources
personal-ai voice
personal-ai start-voice
```

No modo de voz, Enter inicia e outro Enter encerra a gravacao; `/nova` abre outra sessao e `/sair` termina o modo. Os modelos sao carregados somente no primeiro uso e reutilizados. Nenhum WAV temporario e gravado no disco. O usuario confirmou manualmente o funcionamento da voz; as habilidades ainda exigem validacao manual de abertura de sites e aplicativos.

`start-voice` inicia o gateway Hermes no perfil isolado se necessario, espera a API local responder e abre o modo de voz no mesmo terminal. Se ele iniciou o gateway, tenta encerra-lo ao sair. O log de partida fica em `data/voice-gateway.log` e nao deve ser publicado.

No Windows, apos o preparo inicial, um unico terminal basta: `.\.venv\Scripts\personal-ai.exe start-voice`. Se estiver usando PowerShell e o executavel nao estiver disponivel, execute `.\.venv\Scripts\python.exe -m personal_ai start-voice`.

## Identidade, memoria e sessoes na 0.3.0

`personal-ai identity` mostra a identidade ativa. `personal-ai identity --init-local` cria `data/luffy/identity.md` a partir do padrao somente se ainda nao existir; edite esse arquivo para personalizar o Luffy. O preparo do Hermes nao altera o `SOUL.md` existente. O modelo em uso e obtido do LM Studio em cada inicializacao.

As memorias autorizadas e o registro de IDs de sessoes ficam em `data/luffy/state.sqlite3` (ignorado pelo Git). A memoria nao e um ajuste dos pesos do modelo, nem e o historico. O historico e armazenado pelo Hermes no perfil isolado. Remover uma memoria do SQLite nao apaga referencias que ja estejam no historico Hermes; inicie `/nova` para conversar sem o contexto da sessao anterior. O aplicativo envia preferencias e fatos relacionados ao assunto do pedido como dados, sem reenviar o historico completo. A selecao de fatos usa palavras-chave simples; perguntas com sinonimos podem nao localizar uma entrada. `memory list` e a pergunta "o que voce sabe sobre mim?" listam todas. O Hermes gerencia o historico e a compactacao das sessoes.

O Hermes oferece `SOUL.md` e `memories/MEMORY.md`/`USER.md` com limites proprios, mas a escrita dessas memorias pela API depende da ferramenta `memory`. Como nenhuma ferramenta esta habilitada nesta versao, o SQLite local e a unica fonte oficial das memorias declaradas pelo Luffy; os arquivos nativos de memoria Hermes nao sao alterados. Frases reconhecidas como `Luffy, lembre-se de que minha cor favorita é azul` e `Luffy, anote que prefiro respostas curtas` gravam no SQLite antes da confirmacao falada. Uma contradicao pede confirmacao para atualizar. `Luffy, o que você sabe sobre mim?` consulta apenas esse banco. `Luffy, esqueça minha cor favorita` pede `confirmar exclusão` antes de remover do banco. Para frases nao reconhecidas, use os comandos explicitos abaixo. Segredos e credenciais sao rejeitados.

```powershell
.\.venv\Scripts\Activate.ps1
personal-ai identity
personal-ai memory list
personal-ai memory add fact 'minha cor favorita' 'azul'
personal-ai memory add preference 'respostas' 'prefiro respostas curtas'
personal-ai memory edit 1 'verde'
personal-ai memory remove 1
personal-ai memory clear
personal-ai sessions current
personal-ai sessions list
personal-ai sessions new
personal-ai sessions use luffy-ID
personal-ai start-voice
```

`memory remove` e `memory clear` pedem `EXCLUIR`; `--yes` tambem confirma explicitamente. As operacoes de consulta e gerencia de memoria nao precisam que Hermes ou LM Studio estejam ativos. No chat textual, `/nova` inicia nova conversa. `sessions list` mostra apenas sessoes registradas pelo aplicativo a partir desta versao, e `sessions use` continua uma delas quando o historico ainda estiver disponivel no Hermes.

Para verificar a integracao real sem inserir fatos ficticios na memoria do usuario, execute `python scripts\identity_integration.py`. Esse teste usa tres processos, um banco SQLite sintetico separado e uma nova sessao; confere tambem a continuidade apos outro reinicio e remove somente seu banco temporario. O Hermes pode conservar o historico sintetico dessa sessao em seu proprio banco. O comando `python -m unittest discover -s tests -v` executa apenas testes automatizados com mocks e bancos temporarios.

Referencias: [identidade SOUL.md](https://hermes-agent.nousresearch.com/docs/user-guide/features/personality), [memoria nativa](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory), [API e sessoes](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server).

## Habilidades locais na 0.4.3

Texto e voz usam o mesmo registro de habilidades. O roteador reconhece pedidos naturais e alvos do catalogo mesmo com vocativos, pontuacao, repeticoes e expressoes como "pra mim". Perguntas informativas, negacoes, citacoes e pedidos com multiplos alvos nao executam acoes. O caminho deterministico nao chama o modelo. Pedidos possivelmente executaveis que ainda nao forem resolvidos podem ser classificados pelo modelo local em uma sessao separada; a resposta JSON passa por validacao estrita de identificador, parametros e alvo mencionado antes de chegar ao registro fechado e ao gerenciador de permissoes. Uma classificacao invalida ou ambigua pede esclarecimento. O modelo nao aprova acoes nem determina sucesso. Nao existe terminal geral. `config/skills.toml` contem os sites conhecidos. Personalizacoes privadas podem ficar em `data/luffy/skills.toml` sem alterar o arquivo versionado:

O roteador analisa o trecho que contem o pedido apos cumprimentos como "Ola!" ou "Tudo bem?". Um pedido de acao reconhecido e executado pelo registro; um pedido potencial de acao sem alvo seguro usa a classificacao semantica ou solicita esclarecimento. Somente uma conversa sem intencao de acao segue para o chat convencional. Correcoes explicitas como "Nao, eu falei MC Paiva", "procura outra musica dele", "essa nao, coloca outra", "eu quis dizer a Steam" e "tenta novamente" usam apenas o contexto da ultima acao da sessao atual. Esse contexto fica em memoria do processo, expira em quatro minutos e nao autoriza acoes recuperadas do historico Hermes. Mudancas de assunto descartam a referencia. Confirmacoes de URL continuam exigidas em um turno novo para cada pedido.

`--debug-routing` mostra no terminal a versao e os arquivos Python carregados, a transcricao, o caminho deterministico, contextual ou semantico, a validacao, a permissao e o resultado. Para musicas, mostra o termo, a consulta `ytsearch10`, os candidatos, a pontuacao, o motivo de rejeicao e o video selecionado. Ele nao cria um arquivo de diagnostico; a saida pode conter texto privado e so deve ser usada quando voce quiser inspecionar a conversa.

```toml
[sites]
exemplo = "https://example.com/"

[apps]
steam = 'C:\Program Files (x86)\Steam\Steam.exe'

[tools]
yt_dlp_path = 'C:\caminho\yt-dlp.exe'
```

Somente os aliases de aplicativos previstos no codigo aceitam caminhos locais; cada caminho precisa ser absoluto e terminar em `.exe`. O aplicativo procura Steam, VS Code, Calculadora, Bloco de Notas, Explorador e LM Studio em locais conhecidos ou no registro do Windows, sem pesquisar executaveis arbitrarios. Pastas permitidas: Downloads, Documentos e a pasta do projeto. A abertura de pasta nao le seu conteudo.

Exemplos de pedidos: `Luffy, abre o YouTube`, `Você consegue abrir o YouTube para mim?`, `Mano, entra no YouTube`, `Luffy, abre a Steam`, `Luffy, abre a pasta Downloads`, `Luffy, mostra uso de CPU`, `Luffy, toca MC Paiva`. Para URLs HTTP(S) fora do catalogo, o Luffy mostra o endereco e pede `confirmar acao` em outro turno. A confirmacao expira em 90 segundos e se aplica somente ao pedido pendente. Pedidos bloqueados, como exclusao de arquivos, instalacoes e comandos arbitrarios, nao sao encaminhados para execucao.

O yt-dlp usa `--ignore-config` e `--no-download`, consulta ate dez candidatos para musica e avalia termos do artista em titulo e canal, sinais musicais e indicadores de conteudo nao musical. Um ID valido, sozinho, nao torna um video pertinente. Se nenhum candidato passar, nada e aberto e o Luffy oferece a pagina de resultados; peça `abre pesquisa no YouTube por ...` para abri-la. A busca precisa de internet; nenhuma API paga e usada. O retorno do navegador confirma apenas a solicitacao de abertura, nao o carregamento da pagina nem a reproducao.

Consultas de CPU, RAM e disco usam APIs locais do Windows/Python. A GPU e VRAM usam `nvidia-smi` quando disponivel; sem uma fonte confiavel, a VRAM aparece como indisponivel. O controle de volume permanece indisponivel nesta versao: nao foi encontrado um backend Core Audio confiavel ja instalado, e nenhuma dependencia nova foi instalada. O comando correspondente informa a limitacao sem alterar o som.

```powershell
.\.venv\Scripts\Activate.ps1
personal-ai skills list
personal-ai skills doctor
personal-ai permissions list
personal-ai activity list
personal-ai start-voice
```

Para investigar uma transcricao em tempo real sem gravar um log adicional:

```powershell
.\.venv\Scripts\personal-ai.exe start-voice --debug-routing
```

O equivalente textual e `.\.venv\Scripts\personal-ai.exe chat --debug-routing`. O launcher continua verificando que as ferramentas nativas do Hermes estao desabilitadas. O metadado antigo da instalacao editavel no ambiente virtual pode mostrar 0.4.0; o proprio modo de diagnostico informa a versao do codigo realmente importado em `src/personal_ai`.

`activity list` le apenas data, habilidade, status, duracao, motivo codificado e indicador de confirmacao de `data/luffy/activity.sqlite3`. URLs, termos de busca, titulos, audio, credenciais e texto de conversa nao sao gravados na auditoria. O arquivo e ignorado pelo Git. Testes automatizados usam mocks para abertura de sites, aplicativos e pastas. A validacao manual dessas aberturas permanece necessaria.

O LM Studio deve estar ativo em `127.0.0.1:1234` com o modelo configurado carregado e contexto de pelo menos 64.000 tokens antes de iniciar conversa. `start-voice` inicia o gateway Hermes isolado quando necessario, mas nao inicia o LM Studio nem carrega o modelo automaticamente.

Quando o LM Studio estiver parado, execute `lms server start --bind 127.0.0.1 -p 1234`. Consulte `lms ps`; se o Gemma existente nao estiver carregado, use `lms load google/gemma-4-e2b --context-length 65536`. Esse comando reutiliza o modelo instalado e pode pedir confirmacao da CLI. Depois execute `.\.venv\Scripts\personal-ai.exe start-voice` na pasta do projeto.

As [rotas da API Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server) oferecem toolsets e aprovacoes nativos, mas esta versao conserva `platform_toolsets.api_server: []` e recusa conversas caso `/v1/toolsets` indique ferramentas habilitadas. O registro de habilidades locais e separado do modelo e nao depende de tool calling do Gemma. `python scripts\intent_probe.py` testa classificacoes JSON sinteticas do modelo atual sem executar nenhuma habilidade. O Gemma pode errar a classificacao; o aplicativo recusa as respostas invalidas.

## Proxima etapa

Uma interface grafica futura podera mostrar as aprovacoes, a auditoria e a disponibilidade das habilidades. Nao ha GUI nem agente autonomo em segundo plano na 0.4.3.
