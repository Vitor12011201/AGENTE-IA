# Comparação local de transcrição PT-BR

O Whisper Base permanece em `data/voice-models/stt/base`. A conversão Small INT8 está em
`data/voice-models/stt/whisper-small-pt-br`. O padrão versionado continua `base`;
o usuário selecionou o Small em sua configuração privada e o utilizou na validação
manual da v0.6.0. A versão foi considerada suficientemente funcional para continuar,
mas não houve comparação controlada de precisão ou latência entre os dois modelos.
O Small continua uma alternativa experimental. O comparador não abre o
microfone, Hermes, LM Studio, Piper, rede ou habilidades. Não grava resultados.

## Procedimento

1. Grave manualmente WAV PCM16 mono de 16 kHz, um por frase. Use o mesmo microfone e
   distância; inclua uma amostra de silêncio e outra de ruído ambiente sem fala.
   Guarde tudo somente em `data/luffy/stt-samples/` (ignorado pelo Git). Pode usar
   gravações anteriores fornecidas voluntariamente. Não copie arquivos privados para
   diretórios versionados.
2. Crie `data/luffy/stt-manifest.json` como lista JSON. Exemplo:

   ```json
   [
     {"id":"fala01","audio":"data/luffy/stt-samples/01.wav","reference":"Luffy, abre o LM Studio, por favor.","entities":["Luffy","LM Studio"],"intent":"abrir aplicativo"},
     {"id":"silencio","audio":"data/luffy/stt-samples/silencio.wav","reference":"","entities":[],"intent":"nenhuma ação"}
   ]
   ```

3. Execute `.\.venv\Scripts\python.exe scripts\compare_stt.py data\luffy\stt-manifest.json`.
   O comando mede WER, entidades, negações, tempo, tempo de CPU e RAM por perfil em
   processos separados. `--show-text` mostra as transcrições apenas no terminal para
   revisão privada. A saída padrão mostra IDs e métricas, sem transcrições. Para
   comparar o `initial_prompt`, adicione `stt_initial_prompt` em
   `data/luffy/voice.toml`; o script executará Small com e sem esse contexto nos
   mesmos WAVs. Por exemplo: `stt_initial_prompt = "Vocabulário possível: Luffy, LM Studio, Jacareí, MC Paiva."`.
   Remova essa linha para desabilitá-lo. O prompt pode induzir palavras ausentes;
   confira especialmente silêncio, ruído e nomes não pronunciados.

## Frases sugeridas para gravação voluntária

- “Luffy, abre o LM Studio, por favor.”
- “Mano, tá ligado que o MC Paiva lançou outra música, véi?”
- “Meu, procura MC Ryan SP, mas não abre o navegador agora.”
- “O Corinthians ganhou ontem ou foi empate?”
- “Quanto tá o Bitcoin hoje, meu?”
- “Como tá o tempo em São José dos Campos?”
- “Véi, dá pra ir de Jacareí até São José dos Campos agora?”
- “Luffy, abre a calculadora e depois me diz se abriu.”
- “Não abra o LM Studio; só me explique para que ele serve.”
- “Não toque MC Paiva. Eu pedi MC Ryan SP.”
- “Mano, você entendeu o que eu quis dizer, tá ligado?”
- “Nunca abra o navegador por causa desta gravação.”

Grave também frases próprias com sotaque, velocidade e termos usados no dia a dia.
Não ajuste o roteamento ou o prompt apenas para a lista acima. Revise manualmente se
as negações e a intenção sobreviveram à transcrição; WER e correspondência textual
de entidades não capturam todos os erros de sentido. Em silêncio ou ruído sem fala,
qualquer texto transcrito é um possível caso de alucinação. A métrica de RAM é o
working set do processo (inclui modelo e Python); a CPU é tempo de processo, não
porcentagem instantânea. Repetições em ordem alternada ajudam a estimar variação.

## Modelos e procedência

- [Original RodrigoFardin/whisper-small-pt-br](https://huggingface.co/RodrigoFardin/whisper-small-pt-br): Apache-2.0; ajuste de Whisper Small em Common Voice 17.0. O WER de 17,38% no cartão é autorrelatado naquele conjunto e não prevê o resultado aqui.
- [Exportação CTranslate2 INT8 de EtMmohammedHafsati](https://huggingface.co/EtMmohammedHafsati/pt__RodrigoFardin__whisper-small-pt-br__int8): Apache-2.0; revisão `d2e41f57b396da0d6987c6186f0dccef1dba0f71`. O `model.bin` tem 248.203.797 bytes e SHA-256 `a1012131e6254f68ce847ce6362e03a86b6e98148f5504e75fdaf4b92813d1d1`. O repositório informa a origem, mas não fornece uma atestação independente da conversão. Os arquivos baixados têm revisão e hashes fixados; isso verifica integridade da cópia, não equivalência matemática com o original.
- A exportação não traz `tokenizer.json`. O downloader verifica os IDs comuns do vocabulário e copia o tokenizer já instalado do Whisper Base. O carregamento usa caminho local e `local_files_only=True`, sem código remoto. Um segundo de tom sintético fraco foi processado em CPU/INT8 com Faster-Whisper 1.2.1 e CTranslate2 4.9.1 e retornou texto vazio. O teste manual do usuário confirmou uso funcional do Small na v0.6.0, mas não mede WER, superioridade em relação ao Base ou qualidade em outros microfones e sotaques.

Seleção privada do Small já instalado: `.\.venv\Scripts\personal-ai.exe voice-model select whisper-small-pt-br`.
Retorno imediato ao Base: `.\.venv\Scripts\personal-ai.exe voice-model select base`.
`voice-model active` mostra a seleção. Reinicie o modo de voz depois da troca.
