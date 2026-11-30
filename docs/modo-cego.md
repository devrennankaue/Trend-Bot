# Modo cego

No modo cego, o TrendBot responde sem acesso a nenhuma métrica de desempenho:
visualizações, curtidas, comentários, compartilhamentos, salvamentos, taxa de
engajamento e datas de coleta dessas métricas. Isso vale para todas as
perguntas, inclusive as objetivas, como "qual o vídeo sobre futebol com mais
visualizações?". Nesse caso, a resposta é uma **estimativa** feita a partir do
conteúdo dos vídeos. A comparação com as métricas reais é feita depois, fora
do sistema, por quem conduz a pesquisa.

O modo cego é o padrão de `main.py`. O modo anterior, com métricas, continua
disponível com `python main.py --modo completo`.

## Como usar

```powershell
python .\scripts\gerar_corpus_cego.py     # uma vez, ou quando o corpus ou o filtro mudar
python .\main.py                          # cria o índice cego na primeira execução
python .\scripts\exportar_verificacao.py  # planilha para conferir as respostas
```

Na primeira execução, `main.py` gera os embeddings dos 5.000 vídeos com o
`nomic-embed-text` em `data/cego/indice/`. Isso leva tempo, como a
indexação original. O índice antigo, em `data/chroma_ollama_db/`, continua
servindo ao modo completo.

## O que o sistema enxerga

`scripts/gerar_corpus_cego.py` lê `data/corpus_pesquisa_5000.csv` e grava
`data/cego/corpus_cego_5000.csv` só com as colunas da lista branca de
`src/blind_schema.py`: ID, URL, data de publicação, duração, legenda,
transcrição, descrição visual, resumo, análise visual, rótulos de assunto,
música e criador. Uma coluna nova no CSV original não entra no corpus cego
sem ser acrescentada a essa lista.

Proteções no código:

- `BlindCorpus` e o ingestor no modo cego recusam qualquer CSV com colunas de
  desempenho. Assim, o modo cego não consegue abrir o corpus original nem
  por engano.
- O índice cego não grava `play_count` nos metadados.
- O prompt cego proíbe números de desempenho. Se a resposta da LLM trouxer
  números de visualizações, curtidas ou engajamento, ou disser que um vídeo
  "viralizou", o bot pede uma correção. Se o problema continuar, a resposta
  é descartada.
- Os exemplos de um tema são escolhidos por diversidade de conteúdo e de
  criador, não pelos mais vistos.

### Filtro de textos

A descrição visual e o resumo foram gerados por modelo e trazem julgamentos
como "o apelo viral reside...", "a relevância é alta" e "favorece a
viralização". O filtro remove essas frases. Quando a frase também descreve o
vídeo, a parte descritiva fica, como em "Elementos destacados na descrição:
receita simples e passo a passo". A legenda, a transcrição e a análise visual
são do criador ou do próprio vídeo e não são alteradas. As frases delas que
citam números de desempenho apenas vão para a auditoria.

Resultado da versão 1 do filtro nos 5.000 vídeos:

| Campo | Frases removidas | Frases aproveitadas em parte | Frases sinalizadas |
| --- | ---: | ---: | ---: |
| descricaoVideo | 7.988 | 3.792 | |
| resumo | 2.335 | 466 | |
| assuntos_llm (rótulos) | 363 | | |
| postagem | | | 309 |
| transcricaoVideo | | | 80 |
| analiseVideo | | | 65 |

A descrição visual manteve cerca de 80% do texto original. Cada frase
removida, aproveitada ou sinalizada está em `data/cego/auditoria_filtro.csv`,
com o motivo. Vale revisar uma amostra antes de usar os resultados: o filtro
também tira frases que falam de curtidas ou engajamento como assunto do vídeo.
`--sem-aproveitamento` remove as frases avaliativas inteiras, sem guardar
nenhuma parte.

### Criadores

Por padrão, os nomes de usuário viram pseudônimos estáveis (`criador_1a2b3c4d`),
para que o llama3 não reconheça influenciadores famosos e deduza o alcance.
Nomes que aparecem na legenda, na fala ou na descrição continuam no texto. Use
`--manter-nomes` para gerar o corpus com os nomes reais. O link do vídeo
continua o original: ele aparece só para a pessoa e não é enviado à LLM como
evidência.

## Respostas

| Pergunta | Resposta no modo cego |
| --- | --- |
| Contagens de conteúdo ("quantos vídeos falam de BBB?", "quais criadores mais publicam sobre futebol?", músicas mais usadas) | Calculadas no corpus cego, como antes. |
| Tema ("o que estão falando sobre Netflix?") | A contagem vem do corpus, e a LLM analisa até seis exemplos variados: temas, formatos, ganchos, pessoas e o que isso sugere para quem quer criar. |
| Desempenho ("mais visualizações", "mais engajamento", "funciona melhor") | Estimativa da LLM a partir do conteúdo, com o aviso de que não houve acesso às métricas e com os IDs usados. |
| Outras perguntas analíticas | Busca no índice cego e análise da LLM com síntese, padrões, exemplos, leitura para criadores e limitações. |

No modo cego, o limite de geração passa de 256 para 700 tokens, e a janela
de contexto do Ollama vai para 8.192 tokens. Assim cabem os cartões de
conteúdo dos exemplos.

## Verificação manual

Cada sessão do modo cego grava as perguntas e respostas em
`evaluation/respostas_cegas/sessao_<data>.jsonl`, com o tipo da resposta
(estimativa, análise ou contagem), os IDs citados, o modelo, o commit e o hash
do corpus cego. Ao sair do chat, o hash do arquivo da sessão vai para
`evaluation/respostas_cegas/manifesto.csv`.

`scripts/exportar_verificacao.py` junta as sessões numa planilha com colunas
vazias para preencher o valor real, se acertou e observações. A coluna
`integridade` mostra "ALTERADO DEPOIS DE FECHADO" se uma sessão foi editada
depois de fechada. O script não lê métricas: a conferência é feita no CSV
original.

## Limitações

- Todos os vídeos do corpus têm pelo menos 100 mil visualizações. As
  estimativas tratam de desempenho relativo dentro desse grupo.
- O filtro usa padrões de texto. Julgamentos escritos de outra forma podem
  passar, e frases descritivas podem ser removidas por engano.
- Não se sabe se o modelo que gerou a descrição e o resumo teve acesso às
  métricas. Remover as frases avaliativas reduz esse risco, mas não elimina
  outras influências possíveis no texto.
