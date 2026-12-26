# Diário de progresso

**Português** · [English](en/PROGRESS.md)

Registro do que foi testado no episódio de teste (`cgpGGA_jyXA`, 15 min, 316 falas e 189 textos de tela), dos problemas que apareceram, de como foram resolvidos e do que vem a seguir. As decisões de projeto que saíram daqui estão explicadas em [`DECISOES.md`](../DECISOES.md).

## Onde estamos (26/12/2026)

O pipeline completo funciona de ponta a ponta: transcrição com Whisper, alinhamento por palavra, duas traduções locais, revisor, **adaptador** (novo), checagem, encurtador e legenda com o texto de tela no topo. A sala de revisão (`revisar.py`) mostra vídeo e legendas lado a lado e compara versões.

### Comparação de revisores (final)

Mesmas entradas, mesmo prompt, modo econômico, já com a correção do texto de tela duplicado (problema 9 abaixo). A tabela completa, com tokens e custos, está no [README](../README.md#comparação-de-revisores).

| Revisor | Tempo total | Requisições | Dentro do padrão | Alertas | Glossário | Texto de tela | Nota humana (1–5) |
|---|---|---|---|---|---|---|---|
| Groq `gpt-oss-120b` | 18 min 14 s (16 min 05 s esperando os limites) | 65 | 97% | 0 | 100% | 189/189 | 2,90 |
| Gemini `3.8-flash` | 36 min 48 s (9 min 38 s esperando os limites) | 8 | 98% | 0 | 100% | 189/189 | 3,67 |
| Ollama `qwen3:8b` (local, 41% na GPU) | 28 min 49 s | 29 | 93% | 0 | 50% | 189/189 | 3,03 |
| Mistral | — | — | — | — | — | — | descartado (a API passou a exigir o plano Experiment) |

> Nota humana: avaliação cega de 30 falas (opções embaralhadas, sem o nome do revisor), escolhidas entre as que os revisores mais discordam.

### Adaptador (primeiro teste)

Rodado sobre a revisão da Groq, com o contexto "live de jogos da Jisoo; quem fala é mulher":

- 208 das 316 falas reescritas, 8 mudanças descartadas pelas travas (todas por estourar o limite de caracteres);
- 8 requisições ao Gemini (resumo + 4 blocos + encurtador) e 36.679 / 7.604 tokens: centavos de dólar, se fosse pago;
- 96% dentro do padrão depois do encurtador.

| Antes (revisor) | Depois (adaptador) |
|---|---|
| Vou ter muita diversão jogando | Vou me divertir bastante jogando. |
| Sinto que sou alguém que transmite jogos | Tô me sentindo uma streamer de verdade agora! |
| Isso reduz a lista... | A lista diminuiu! |
| Você já esteve em um grupo? | Já fez parte de um grupo? |
| Uau! Que arrepio | Nossa, fiquei arrepiada! |

O adaptador também usou o contexto do episódio para trocar "jogo de tiro" por "jogo da SUE" (os minijogos de ramyeon e de vestir). Provavelmente é a correção de um erro de reconhecimento ("슈 게임" lido como "슈팅", *shooting*), mas ainda falta conferir no vídeo.

## Problemas encontrados e soluções

| # | Problema | Causa | Solução |
|---|---|---|---|
| 1 | Cota do Gemini acabou no meio do primeiro episódio | 20 requisições por dia por modelo, e cada lote do revisor era uma requisição | Rodízio entre modelos Gemini, reserva automática em outro provedor, e o Gemini foi para o adaptador, que precisa de poucas chamadas |
| 2 | Mistral recusou o modelo grande (403) e depois tudo (402) | O Large não está no plano gratuito; depois a API passou a exigir o plano Experiment ativo | Mistral saiu; a Groq virou o revisor principal |
| 3 | Ollama levava 84 min para revisar um episódio | O driver da NVIDIA emprestava RAM para a placa (memória compartilhada), muito mais lenta | `num_ctx` menor, `keep_alive`, opção `num_gpu` e a configuração do driver documentada; revisão econômica (triagem sem IA + o modelo só escreve o que muda). Hoje: 47 min |
| 4 | O encurtador apagava o texto de tela (34 de 95 sumiram) | Fala e texto de tela estavam na mesma legenda | Camadas separadas: o texto de tela tem tradutor e revisor próprios, nunca é encurtado e vai para o topo com `{\an8}` |
| 5 | O vídeo aparecia sem imagem na sala de revisão | MKV com AV1/VP9, que o navegador não toca | Aviso com o comando do ffmpeg, botão de converter para MP4 e o yt-dlp baixando em H.264 |
| 6 | VS Code "travado" por mais de 1 h | A biblioteca do Gemini repetia o pedido em silêncio, respeitando um "tente de novo em horas", sem timeout | Timeout de 3 min, sem as novas tentativas da biblioteca; quem decide esperar ou trocar é o nosso código, que avisa no terminal |
| 7 | Erro 504 do Gemini derrubava o script | O 504 não estava na lista de erros passageiros, e dois modelos sobrecarregados podiam virar um pingue-pongue sem fim | 500/502/504/timeout contam como instabilidade: espera, troca cada modelo uma vez e passa para a reserva (OpenRouter) |
| 8 | Legendas corretas, mas literais demais | Tradutores veem poucas falas, o revisor escolhe entre A e B, a triagem aceita versões literais e a Groq vê 25 falas por vez | Adaptador de cena inteira ([decisão 15](../DECISOES.md#15-adaptador-de-cena-inteira)); o encurtador agora mantém o registro coloquial ("vou pôr", não "porei") |
| 9 | Texto de tela aparecendo duas vezes (topo e embaixo) | Traduções antigas, de antes da separação tela/fala, sem registro de origem: `None == None` deixava passar e o texto de tela virava fala | Tradução de linha sem fala é descartada, e a saída só põe fala em linha que tem coreano ou inglês |
| 10 | Tabela misturava medições antigas e a avaliação cega saía cedo | Medições com entradas diferentes entravam na mesma tabela | Só entram medições com a assinatura das entradas atuais; a avaliação cega espera todos os revisores |

## Próximos passos

**Segunda-feira (30/11)**

1. **Prompts:** regras do glossário (JISOO, concordância feminina, boina, ídolo, estreia, "they" no singular) e critérios de alerta do revisor mais fortes.
2. **Adaptador e encurtador:** encurtar só quando for necessário e sem perder o sentido, usando o encurtamento principalmente para passar o modo de fala (formal, informal, descontraído). Tratar a duplicação entre o texto de `()`/`[]` e a fala, que muitas vezes repete o que a pessoa diz.
3. **Fragmentos soltos do Whisper:** palavras coreanas que caem fora de qualquer fala em inglês viram legendas de uma palavra ("Eu", "Meu"). Juntar à fala vizinha ou descartar quando forem só um pedaço.
4. ~~**Terminar a comparação** com as entradas corrigidas: Groq, Gemini e Ollama de novo, conferência no `revisar.py`, avaliação cega e tabela no README.~~ **Feito (26/12/2026); falta conferir no `revisar.py`.**

**Depois**

5. **Interface** para rodar o programa: colar o link ou enviar o MP4 e escolher a saída (`.srt` ou MP4 legendado).
6. **OCR / visão computacional para o texto de tela:** achar onde está a legenda coreana da edição na imagem, ler o que diz, borrar ou cobrir e escrever a tradução no mesmo lugar (pode passar um pouco do tamanho), sem bater na legenda de fala.
7. **Posicionar cada texto de tela no lugar exato** a que pertence, incluindo o que hoje nem é traduzido (por exemplo, os balões de fala do Akinator).
8. **Comparação só entre modelos locais** (`qwen3:4b` como revisor).
9. **Vídeos sem arquivo de legenda:**
   - com a legenda em inglês gravada na imagem: ler o inglês por OCR, com os tempos de quando ele aparece e some, e usar como a fonte B (mesma base do item 6);
   - sem legenda nenhuma: hoje já funciona só com o Whisper (`transcrever.py --traduzir`), mas com uma fonte só, sem a dupla checagem. Avaliar uma segunda fonte (por exemplo, a transcrição traduzida direto pelo Whisper ou por outro modelo) e testar num vídeo real.

**Meta de qualidade:** chegar ao nível das fansubs que adaptam fala e texto de tela, como a checkmatesubs (BLACKPINK).
