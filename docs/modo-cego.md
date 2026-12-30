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
| Tema ("o que estão falando sobre Netflix?") | A contagem vem do corpus, e a LLM analisa até quatro exemplos variados: temas, formatos, ganchos, pessoas e o que isso sugere para quem quer criar. |
| Desempenho ("mais visualizações", "mais engajamento", "funciona melhor") | Estimativa da LLM a partir do conteúdo, com o aviso de que não houve acesso às métricas e com os IDs usados. |
| Análise de um assunto, música, hashtag, trend ou comparação ("como reagem a jogos da Libertadores?", "o que fazem com a música Six Seven?", "diferença entre funk e sertanejo") | Recorte lexical (`src/lexical_scope.py`): o termo mais raro da pergunta no corpus, ou o nome de uma música, escolhe os vídeos; os outros termos os ordenam. A LLM analisa quatro deles, sem repetir criador. Comparações recebem dois exemplos de cada lado. |
| Hashtags que aparecem junto com #X | Contadas nas legendas dos vídeos que usam #X. |
| Outras perguntas analíticas (nenhum termo da pergunta aparece no corpus) | Busca no índice cego e análise da LLM com síntese, padrões, exemplos, leitura para criadores e limitações. |

Temas compostos, como "esportes e futebol" ou "ferramentas de IA e filtros", são
separados em partes, e a contagem inclui os vídeos que mencionam qualquer uma
delas. A resposta mostra as partes usadas ('esportes' ou 'futebol'). Quando
nenhum vídeo menciona o tema literalmente, o modo cego não para em "não
encontrei": a pergunta segue para a busca semântica no índice cego, que pode
achar vídeos do assunto escritos com outras palavras.

O modelo padrão é o `qwen2.5:1.5b` (`ollama pull qwen2.5:1.5b`), leve o bastante para
notebook só com CPU. Se ele não estiver instalado, o bot usa outro modelo leve que
estiver (`llama3.2:3b`, `qwen2.5:3b`, `llama3.2:1b`) ou, por último, o `llama3`.
Variáveis de ambiente (no PowerShell, `$env:NOME = 'valor'` antes de `python main.py`):

| Variável | Padrão | O que faz |
|---|---|---|
| `TRENDBOT_MODELO` | `qwen2.5:1.5b` | Modelo do Ollama usado na análise |
| `TRENDBOT_TIMEOUT` | `90` | Segundos que o modelo tem por pergunta, somando a tentativa de correção |
| `TRENDBOT_THREADS` | metade dos núcleos | Threads de CPU do Ollama; menos threads deixam a máquina livre |
| `TRENDBOT_TOKENS` | `300` | Limite de tokens gerados |
| `TRENDBOT_EXEMPLOS` | `3` | Cartões de vídeo enviados ao modelo |
| `TRENDBOT_CONTEXTO` | `8192` | Janela máxima; cada chamada usa a menor que cabe o prompt |

A chamada ao Ollama é feita em streaming. Quando o prazo acaba, o bot fecha a
conexão, o que cancela a geração no Ollama e libera a CPU, e a resposta é montada
sem LLM: quantos vídeos mencionam o tema, de quantos criadores, grupos de conteúdo,
hashtags e músicas mais frequentes no recorte, e exemplos com o resumo de cada vídeo.
Termos com letras e número, como `bbb26`, também encontram a grafia `bbb 26`.

Ao iniciar, o bot carrega o modelo na memória (aquecimento), para a primeira pergunta
não pagar esse tempo; o modelo fica carregado por 30 minutos sem uso. O prompt do modo
cego é curto (cerca de 3.600 caracteres com 3 cartões; a descrição visual só entra quando
o vídeo não tem resumo). Se o modelo esquecer o formato `[Vídeo ID: ...]`, a resposta é
aceita e os vídeos analisados são anexados como fonte, sem uma segunda chamada. O log da
sessão (`evaluation/respostas_cegas/`) guarda, em `ollama_tempos`, quanto o Ollama gastou
para carregar o modelo, ler o prompt e gerar a resposta.

Na pergunta "quais criadores falam sobre X", cada criador vem com os assuntos
mais frequentes nos rótulos dos seus vídeos e a primeira frase do resumo de um
exemplo. Assim o pseudônimo vem acompanhado do tipo de conteúdo que o perfil
publica.

## Conversa

O TrendBot funciona como chat, e a resposta segue o tom de conversa: primeiro a resposta
direta, depois de dois a quatro exemplos concretos do corpus (o que o vídeo faz nos
primeiros segundos, formato, tom, texto na tela, música) e, no fim, uma dica prática para
quem quer criar. A linha "(Base: ...)" mostra quantos vídeos sustentam a resposta.

Perguntas de continuação usam a pergunta anterior, sem chamada extra à LLM:

| Você escreve | O bot entende |
| --- | --- |
| "e sobre futebol?" | A pergunta anterior com o termo principal trocado por "futebol". |
| "mais exemplos" ou "outros vídeos" | A pergunta anterior, sem repetir os vídeos já mostrados. |
| "o que esses vídeos têm em comum?" | A nova pergunta sobre os mesmos vídeos da resposta anterior. |

O histórico enviado ao llama3 guarda as duas últimas trocas, com cada resposta cortada em
500 caracteres e sem links.

## Avaliar todas as perguntas

`scripts/avaliar_modo_cego.py` roda as perguntas de `data/perguntas.txt` e grava um CSV em
`evaluation/avaliacao_cega/`, com a rota, o recorte, os IDs usados, o tempo e se houve
resposta alternativa. Essas respostas não entram nas sessões de verificação.

```powershell
python .\scripts\avaliar_modo_cego.py --rapido --alternativas   # sem llama3, segundos por pergunta
python .\scripts\avaliar_modo_cego.py --perguntas 2,9,16         # com llama3, só essas
```

O modo rápido troca a LLM por uma resposta fixa e não usa a busca semântica. Serve para
conferir para onde cada pergunta vai e quais vídeos entram no contexto. Com o llama3 em
CPU, rode poucas perguntas por vez.

## Verificação manual

Quando a LLM erra o formato das fontes, como em "(Vídeo ID 123)" ou "[Vídeo ID: 1, 2]",
o bot converte para "[Vídeo ID: 1] [Vídeo ID: 2]" antes de validar. Se mesmo assim a
resposta for rejeitada, o registro da sessão guarda em `diagnostico` o rascunho
rejeitado e o motivo (`problemas_rascunho`), junto com a rota e os tempos.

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

### Perguntas sobre músicas

Perguntas sobre música, áudio ou som são respondidas direto do corpus, sem LLM: as
músicas que mais se repetem nos vídeos do assunto, com a contagem de som original. Quando
o assunto é dança, entram só vídeos com pessoas (análise visual) em que a descrição visual
mostra alguém dançando ou a legenda tem hashtag de dança (`#danca`, `#dancinha`,
`#coreografia`, `#passinho`...). O grupo "Música e dança" não conta sozinho, porque também
reúne cantores, clipes e shows sem ninguém dançando.

## Medir o acerto com as suas perguntas

Você faz as perguntas no chat; o bot não conhece nenhuma antes. A resposta certa fica num
script separado, que não usa IA:

```powershell
python .\main.py                        # pergunte, por exemplo: 10 vídeos de novela mais vistos
python .\scripts\ver_gabarito.py        # escolha a pergunta e compare com o dataset original
python .\scripts\ver_gabarito.py --placar   # soma os acertos de todas as perguntas
```

O bot reconhece pedidos de lista ou de um vídeo só ("qual o vídeo de X mais visto?"), por
views, curtidas, comentários, compartilhamentos, salvamentos ou engajamento. Verbos de pedido
("faça", "liste", "me mostre") não entram no tema (`src/blind_ranking.py:topic_of()`). Outras
perguntas não têm nota automática; o script mostra os números reais dos vídeos citados.

**Como sai a lista.** Um vídeo entra no tema quando ele aparece em pelo menos dois destes
textos: resumo, legenda e rótulos de assunto (basta um se o tema tiver menos de 40 vídeos
assim). O modelo lê os 40 mais ligados ao tema, em grupos de 8, e escolhe os mais fortes de cada
grupo. `TRENDBOT_RANKING` muda os 40 e `TRENDBOT_RANKING_TIMEOUT` o prazo de 240 s. Pedir uma nota de 0 a
100 por vídeo não funcionou: o `qwen2.5:1.5b` deu 100 a todos.

**Comparação justa.** O registro da sessão guarda os vídeos do tema, os lidos e os escolhidos. O
script mostra o acerto entre os lidos e no tema inteiro, sempre ao lado do que o chute acertaria.

**Proteção contra vazamento:**

- `src/leak_guard.py` fica ligada no chat cego: o programa só abre o corpus cego, o índice
  cego, o cache de nomes (sem métricas) e o registro da própria sessão. Abrir o dataset original
  ou acessar a internet dá erro.
- No ranking, o modelo não recebe ID (o ID do TikTok revela a data), link, criador nem data.
  Números de audiência e menções a "viral" na legenda ou na fala são retirados.
- A ordem de leitura e os desempates são sorteios que dependem só do ID.

Conferência de 23/12/2026 nos 5.000 vídeos: a ordem das linhas e o ID quase não têm relação
com as views (correlação de -0,03 e -0,04), assim como a quantidade de frases removidas pelo
filtro (0,01).

### Teste automático (opcional)

`scripts/teste_cego_responder.py` faz perguntas prontas (cinco temas e 50 duelos de "qual teve
mais views?"), e `scripts/teste_cego_nota.py` gera um relatório. Nada disso é lido pelo chat.
Cada texto enviado ao modelo é conferido, e as respostas são lacradas com um hash. `--simular`
roda sem Ollama, com respostas sorteadas. Se o bot for ajustado depois de um relatório, repita
com outros `--temas` e outra `--semente`.
