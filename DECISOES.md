# Decisões de projeto

**Português** · [English](docs/en/DECISIONS.md)

Registro das escolhas que moldaram o Legendador, com o problema que cada uma resolve e o que foi deixado de lado. Ordem aproximada em que surgiram.

---

## 1. Duas traduções independentes + revisor, em vez de uma tradução direta

**Problema.** Tradução automática direta do coreano erra nuance e honoríficos; a legenda oficial em inglês às vezes simplifica ou adapta. Qualquer uma sozinha erra em silêncio.

**Decisão.** Traduzir pelos dois caminhos (KO → PT e EN → PT) e ter um terceiro agente que compara as duas versões com o original. Quando elas divergem e o revisor não tem certeza, a fala vai para o relatório com `alerta`.

**Custo.** O dobro de tokens de tradução. Aceitável porque a tradução roda localmente.

## 2. Tradução local, revisão na nuvem

**Problema.** Uma API de ponta para tudo esgotaria qualquer camada gratuita; um modelo local para tudo revisaria mal.

**Decisão.** Tradutores no Ollama (`qwen3:4b`, cabe inteiro nos 4 GB da RTX 3050) e revisor via API. A tradução concentra a maior parte dos tokens (duas passadas por episódio); a revisão é uma passada só e é onde a qualidade do modelo mais pesa.

**Alternativa descartada.** `qwen3:8b` como tradutor: melhor, mas não cabe na VRAM e fica 3 a 5 vezes mais lento. Fica como opção no `config.yaml`.

## 3. Modelos carregados um de cada vez

4 GB de VRAM não comportam dois modelos. O pipeline roda o Tradutor A no episódio inteiro, depois o B, depois o revisor. Mais lento que paralelo, mas funciona no hardware disponível.

## 4. A minutagem nunca passa pelo modelo

Os agentes recebem e devolvem só texto, identificado por `id`. Tempos vêm de uma legenda humana ou das palavras do Whisper; quebra de linha, velocidade de leitura e sobreposições são calculadas em código. Assim nenhum modelo consegue dessincronizar a legenda.

## 5. Whisper com tempo por palavra e detector de voz

**Problema.** A legenda automática do YouTube marca o tempo por blocos e atravessa música e silêncio, onde o Whisper também costuma inventar frases ("시청해주셔서 감사합니다", "thanks for watching").

**Decisão.** `faster-whisper` com `word_timestamps`, detector de voz (Silero VAD) antes da transcrição, `condition_on_previous_text=False` contra repetições em loop, filtro de frases alucinadas conhecidas e correção da "palavra esticada" (a primeira palavra depois de um silêncio que o Whisper faz começar cedo demais). As legendas são cortadas nas pausas reais, na pontuação e por tamanho/duração.

**Resultado no teste.** 15 minutos de áudio transcritos em 58 segundos na GPU.

## 6. Áudio extraído pelo ffmpeg

O leitor interno do `faster-whisper` usa o PyAV, e versões novas do PyAV (que vêm com o Python 3.14) removeram um parâmetro que ele usa (`metadata_errors`). Em vez de fixar uma versão antiga, o áudio é extraído pelo ffmpeg (mono, 16 kHz, direto para a memória). O ffmpeg já era dependência para juntar a legenda ao vídeo e tem uma interface estável.

## 7. Alinhamento por palavra, não por legenda

**Problema.** Whisper e legenda oficial cortam as falas em lugares diferentes (227 legendas do Whisper contra 417 da oficial no vídeo de teste). Casar legenda com legenda atribuía cada fala coreana a uma só fala inglesa, e 208 das 417 ficavam sem coreano.

**Decisão.** Quando o coreano vem do Whisper e os tempos vêm da legenda inglesa, cada **palavra** coreana vai para a fala inglesa em que ela cai (pelo meio da palavra, com tolerância de 1 s).

**Resultado.** Falas sem coreano: 208 → 123, e quase todas as restantes são texto de tela (`[Akinator]`), que não têm fala mesmo.

## 8. Saída estruturada validada pela API

Sem schema, modelos às vezes devolvem JSON fora do formato e o lote é repetido, gastando tempo e cota. Cada provedor usa o mecanismo mais forte que oferece: schema nativo (Gemini, Ollama) ou `json_schema` estrito (Groq, OpenRouter). Se um modelo recusar o modo estrito, o cliente recua sozinho para `json_schema` simples e depois para `json_object`. Mesmo assim, o código confere os `id` devolvidos e pede de novo o que faltar.

## 9. Respeitar limites em vez de colidir com eles

As camadas gratuitas limitam coisas diferentes: o Gemini, requisições por dia (20 por modelo no teste); a Groq, tokens por minuto (8 mil) e por dia (200 mil); a OpenRouter, 20 requisições por minuto e 50 por dia nos modelos gratuitos.

- **Groq:** o cliente estima o tamanho de cada pedido, acompanha uma janela de 60 s e os cabeçalhos `x-ratelimit-remaining-tokens` / `x-ratelimit-reset-tokens`, e espera antes de estourar. Pedidos que nunca caberiam levantam `LoteGrandeDemais` antes de serem enviados, e o lote é dividido.
- **Limite diário móvel:** se a API diz "tente de novo em 1m30s", vale esperar; se a espera for longa, é cota esgotada.
- **Gemini:** cada modelo tem a própria cota diária; o cliente passa por uma lista de modelos reserva.
- **Entre provedores:** `ComReserva` troca de provedor quando a cota do principal acaba.
- **Progresso salvo por lote:** qualquer interrupção é retomada de onde parou.

## 10. Groq como revisor principal

A cota gratuita do Gemini (20 requisições por dia por modelo) acabou no meio do primeiro episódio de teste, quando cada lote do revisor era uma requisição. A primeira troca foi para a Mistral, mas o modelo grande não está liberado no plano gratuito e, depois, a API passou a exigir o plano Experiment ativo (erro 402), que também pode usar os dados enviados para treino. A Groq (`gpt-oss-120b`) revisou o episódio inteiro no plano gratuito, com 98% das falas dentro do padrão, e virou a principal; o Gemini ficou como reserva automática e foi para onde o contexto longo dele rende mais: o adaptador (decisão 15).

## 11. Comparação justa entre revisores

Para comparar Groq, Gemini e Ollama:

- **Mesmas entradas e mesmo prompt.** Todos revisam as mesmas traduções A e B, salvas antes; mudar o prompt por modelo faria a diferença vir do prompt.
- **Mesmo patamar de configuração.** Raciocínio em "low" onde o modelo tem (Groq gpt-oss, Gemini 3.x) e desligado no `qwen3` local; saída estruturada em todos. Um modelo pensando no máximo e outro no mínimo distorceria custo e tempo.
- **Sem reserva durante a medição.** Cada coluna é um provedor só.
- **Custo medido, não estimado de cabeça.** Tokens reais de cada resposta × preço publicado; custo real é zero (camada gratuita ou local), e a tabela mostra também quanto custaria pagando.
- **Avaliação humana cega.** As versões aparecem embaralhadas, sem o nome do revisor, numa amostra que prioriza falas em que os revisores discordam — onde a nota diz alguma coisa.

## 12. Revisão econômica

**Problema.** No primeiro teste, o revisor local (`qwen3:8b`, que não cabe inteiro nos 4 GB e roda em parte na RAM) levou quase 1 hora para um vídeo de 15 minutos. O gargalo era o texto gerado: para cada fala o revisor reescrevia a legenda inteira, mais escolha, alerta e nota (~50 tokens), mesmo quando só escolhia A ou B. Num modelo local, cada token de saída é gerado um por vez.

**Decisão.**
- **Triagem sem IA:** falas em que A e B têm 90% ou mais de semelhança, e em que os termos do glossário estão traduzidos como combinado, são aceitas direto.
- **Saída mínima:** para "A" ou "B" sem mudança o revisor devolve `texto` vazio, e o código recupera a versão escolhida; só "fusao" e "nova" trazem texto.
- **Mais do modelo na GPU:** contexto de 4096 no Ollama, `keep_alive` entre os lotes e, no servidor, `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0`. A comparação mede quanto do modelo ficou na VRAM.

**Por que não RAG.** Recuperar contexto aumenta o texto de entrada, o que deixa cada pedido mais lento. RAG faz sentido para qualidade (uma memória de tradução entre episódios), não para velocidade.

**Justiça da comparação.** A triagem é determinística e o modo de revisão vale para todos os revisores; mudar o modo invalida as medições anteriores (a assinatura das entradas inclui o modo).

**Descartado por enquanto.** Trocar o revisor local pelo `qwen3:4b`, que cabe inteiro na GPU: fica para uma comparação só entre modelos locais.

## 13. Texto de tela e fala em camadas separadas

**Problema.** As legendas oficiais de programas coreanos juntam na mesma linha o texto que a edição coloca na imagem e a fala: "[Jogo de aquecimento] Este é um jogo que nunca vi antes". O Whisper só ouve a fala, então a tradução A (do coreano) nunca tinha o texto de tela. Na primeira rodada com o Ollama, 34 das 95 falas com texto de tela o perderam: o revisor escolhia A, ou o encurtador cortava o texto de tela para caber no limite de leitura, às vezes mudando o sentido ("[No momento da gravação] (6 meses desde o debut solista)" virou "Pergunta 6 meses depois do debut").

**Decisão.**
- **Separar no alinhamento:** tudo entre `[...]` ou `(...)` vira a camada de tela (inclusive colchetes abertos numa linha e fechados na seguinte); o resto é a fala.
- **Fala:** segue o fluxo normal (duas traduções, triagem, revisor, encurtador), agora sem o texto de tela atrapalhando a comparação entre A e B e o limite de caracteres.
- **Tela:** traduzida só a partir da legenda de onde veio (não existe versão falada para comparar) e conferida por um revisor próprio, no mesmo modo econômico; nunca é encurtada.
- **Saída:** o texto de tela vira uma legenda própria no topo da tela (`{\an8}`), com o mesmo tempo da fala, como fazem os streamings para texto que aparece na imagem. O `pysubs2` remove essa tag, então o SRT é escrito por uma função própria. Há a opção `tela.posicao: junto` para quem preferir na mesma legenda.

**Cache que acompanha a origem.** Separar as camadas muda o texto de origem de muitas falas. As traduções agora guardam o texto que as gerou; se a origem mudar, a tradução é refeita e a revisão daquela fala é descartada. Sem isso, a tradução antiga (com o texto de tela) continuaria no cache.

**Resultado no vídeo de teste.** 188 das 417 falas têm texto de tela (144 só texto de tela); a fala restante fica com o coreano encaixado palavra por palavra.

**Próximo passo.** Vídeos sem legenda oficial não têm texto de tela nenhum, porque o Whisper não vê a imagem. Ler o texto da imagem (OCR em quadros do vídeo, ou um modelo de visão) fica como um projeto à parte.

## 14. Nada de conteúdo de terceiros no repositório

Vídeos, legendas oficiais, traduções do episódio de teste e a planilha de avaliação ficam fora do Git (`.gitignore`). O repositório publica código, métricas e a tabela comparativa. Os testes usam legendas sintéticas escritas para o projeto.

## 15. Adaptador de cena inteira

Ouvindo as primeiras legendas revisadas, o sentido estava certo, mas o português soava traduzido: frases partidas entre duas legendas sem continuidade ("Eu jogava jogos de tiro e me" / "divertia muito..."), pedaços soltos ("Meu", "Eu"), decalques do inglês ("Vou ter muita diversão jogando"), o verbo *to be* ao pé da letra e infinitivo onde o português usa gerúndio ou particípio.

A causa era o desenho, não só o modelo: os tradutores veem poucas falas vizinhas, o revisor tem a tarefa de escolher entre A e B (no modo econômico, a maioria vira "fica com B"), a triagem aceita sem IA as falas em que A e B concordam, muitas vezes justamente na versão literal, e a Groq vê só 25 falas por vez por causa do limite de tokens por minuto.

Por isso entrou uma etapa própria, depois do revisor:

- **Contexto longo.** O adaptador lê blocos de ~120 falas, com 8 vizinhas de cada lado como contexto, e um resumo do episódio feito numa chamada só (quem fala, gênero, tom, termos recorrentes). Por isso usa o Gemini: com 1M de tokens de contexto, um vídeo de 15 minutos sai em cerca de 4 requisições, bem dentro das 20 por dia. A reserva é um modelo gratuito da OpenRouter, fixo (nada de roteamento automático, que misturaria estilos no mesmo episódio).
- **Só o que muda.** O modelo devolve apenas as legendas que reescreveu; o resto não gasta tokens de saída.
- **Travas no código.** Cada mudança é conferida: id de fora do bloco, texto vazio ou a letra "A"/"B" no lugar do texto, nome do glossário que sumiu (a não ser que tenha ido para a legenda vizinha) e legenda que estoura muito o limite são descartados, e a fala fica como o revisor deixou.
- **Os tempos continuam fixos.** O adaptador pode passar palavras de uma legenda para a vizinha, mas cada `id` continua existindo; ele nunca junta nem apaga legendas.
- **Comparável.** A versão anterior fica guardada (`texto_antes_de_adaptar` e `saida/<ep>.revisada.pt-BR.srt`), e o `adaptar.py` roda o adaptador sobre as revisões da comparação sem gastar de novo com tradutores e revisor; no `revisar.py`, as duas versões aparecem lado a lado.
