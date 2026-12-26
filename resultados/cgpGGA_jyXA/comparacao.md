# Comparação de revisores — cgpGGA_jyXA

Episódio de teste: `cgpGGA_jyXA` (15 min de vídeo, 316 falas). Mesmas entradas e mesmo prompt para todos os revisores (KO do Whisper, legenda oficial em EN, traduções A e B do `qwen3:4b` local). Revisão no modo `economico`; 25 falas em que A e B já concordavam foram aceitas sem IA, iguais para todos.

| Revisor | Modelo | Tempo total | Espera por limites | Requisições | Tokens (entrada / saída) | Custo real | Custo se fosse pago | Custo por hora de vídeo | Dentro do padrão | Alertas | Aderência ao glossário | Texto de tela preservado | Nota humana (1–5) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **groq** | `openai/gpt-oss-120b`<br><sub>raciocínio low · json schema estrito</sub> | 18 min 14 s | 16 min 05 s | 65 | 67.933 / 46.067 | US$ 0.00 | US$ 0.0378 | US$ 0.1497 | 97% | 0 | 100% | 189/189 | 2.90 (n=30) |
| **gemini** | `gemini-3.8-flash`<br><sub>raciocínio low</sub> | 36 min 48 s | 9 min 38 s | 8 | 33.614 / 14.680 | US$ 0.00 | US$ 0.0803 | US$ 0.3177 | 98% | 0 | 100% | 189/189 | 3.67 (n=30) |
| **ollama** | `qwen3:8b`<br><sub>raciocínio desligado · 41% na GPU</sub> | 28 min 49 s | 0 s | 29 | 45.039 / 10.649 | US$ 0.00 | local | local | 93% | 0 | 50% | 189/189 | 3.03 (n=30) |

- **Custo real:** as APIs rodaram na camada gratuita; o Ollama roda no próprio notebook (RTX 3050, 4 GB), sem custo de API. **Custo se fosse pago:** tokens medidos × preço por milhão de tokens (configurável em `config.yaml`, seção `comparacao`).
- **Dentro do padrão:** falas com no máximo 2 linhas de 42 caracteres e até 17 caracteres por segundo, depois do encurtador.
- **Nota humana:** avaliação cega (as opções aparecem embaralhadas, sem o nome do revisor) numa amostra que prioriza falas em que os revisores discordam.
