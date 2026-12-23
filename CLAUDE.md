# CLAUDE.md: contexto para o Claude Code

Projeto: pipeline de agentes que transcreve e traduz legendas de vídeo para PT-BR (coreano e inglês, com dupla checagem). Roda no Windows, no VS Code, com Python 3.14 e um `.venv` na raiz. A GPU é uma RTX 3050 de 4 GB, para o Whisper e o Ollama.

Leia antes de mudar algo:
- `README.md`: o fluxo e os comandos;
- `DECISOES.md`: o porquê de cada escolha, com 15 decisões;
- `docs/PROGRESSO.md`: o estado atual, os problemas já resolvidos e os **próximos passos**, que são a lista de tarefas;
- `PROMPTS.md`: o texto que cada agente recebe. Ao mudar um prompt, atualize esse arquivo e a versão em inglês em `docs/en/`.

## Regras do projeto

- **Nunca commitar** `.env`, vídeos nem legendas de terceiros: `entrada/`, `saida/`, `trabalho/` e, em `resultados/`, os `estado.json`, `.srt` e arquivos da avaliação cega. Já as métricas e as tabelas de `resultados/` são públicas. O `.gitignore` já cobre tudo isso. As legendas de vídeos de artistas não vão para o repositório público; para demonstração, use um trecho curto ou os exemplos inventados de `exemplos/`.
- A documentação é bilíngue: toda mudança em `README.md`, `DECISOES.md`, `PASSO_A_PASSO.md`, `PROMPTS.md` ou `docs/PROGRESSO.md` também vai para `README.en.md` e para `docs/en/`.
- Antes de dar algo por terminado, rode `python -m pytest -q` e `ruff check .`. Os testes usam o cliente `simulado` e nunca chamam API.
- Mudou um prompt ou uma trava do revisor ou do adaptador? Incremente `VERSAO_REVISOR` em `nucleo/agentes.py` ou `VERSAO_ADAPTADOR` em `nucleo/adaptador.py`, para o progresso salvo ser refeito.
- **Durante uma rodada de `comparar_revisores.py`**, não mexa em prompts, glossário, alinhamento nem `config.yaml`: isso muda as entradas no meio da medição.
- O `glossario.yaml` local está desatualizado de propósito até a comparação terminar, para todos os revisores serem medidos com o mesmo glossário. Depois, sincronize com o do repositório.

## Comandos que demoram

Rodar em um terminal separado, sem ficar olhando:
- `python comparar_revisores.py --nome cgpGGA_jyXA --refazer --provedores groq gemini ollama` leva cerca de 1h20;
- o Ollama sozinho leva uns 47 min; o Gemini tem 20 requisições por dia por modelo, e a Groq, 200 mil tokens por dia.

## Episódio de teste

`cgpGGA_jyXA`: 15 min, 316 falas e 189 textos de tela. Os arquivos são `entrada/cgpGGA_jyXA.en.srt` (legenda oficial), `saida/cgpGGA_jyXA.ko.srt` (do Whisper) e `trabalho/cgpGGA_jyXA/`.
