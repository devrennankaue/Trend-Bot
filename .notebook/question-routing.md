# Roteamento de perguntas
> Métricas do corpus selecionado e respostas com fontes

Entry: `main.py:main()`
Flow: `main.py:main()` → `src/bot.py:TrendBot.ask()` → `src/corpus_metrics.py:CorpusMetrics.answer()` → RAG em `src/bot.py:TrendBot._answer()`.

- `src/corpus_metrics.py:CorpusMetrics.answer()` lê `data/corpus_pesquisa_5000.csv` para contagens e rankings; preserva `IDPostagemFonte` como ID público.
- `src/genre_analysis.py:compare_engagement()` cria grupos textuais provisórios e compara medianas de `taxaEngajamento_mais_recente`. Regras e limites em `docs/criterios-generos-engajamento.md`.
- `src/bot.py:TrendBot._answer()` recebe no máximo os trechos de `src/retriever.py`; eles não representam amostra estatística do corpus.
- Perguntas sobre formato típico usam exemplos observáveis. Se a LLM recusar ou não citar IDs válidos, `src/bot.py:TrendBot._pattern_examples()` mostra trechos recuperados; `src/retriever.py:TrendRetriever.find_examples()` complementa com busca textual quando a recuperação semântica não encontra o assunto.
- Para vídeos presentes no corpus selecionado, `src/corpus_metrics.py:CorpusMetrics.example_summaries()` fornece frases completas do resumo à resposta alternativa, removendo alegações de potencial de viralização.
- Ranking de vídeos com menção textual a humor por visualizações: `src/corpus_metrics.py:CorpusMetrics._humor_views_answer()`. Filtro provisório no início do resumo ou descrição visual, sem rótulo validado de conteúdo.
- Consultas abertas sobre assuntos usam `src/corpus_metrics.py:CorpusMetrics._topic_answer()` no CSV selecionado; a resposta cita exemplos e não interpreta comentários.
- `src/corpus_metrics.py:CorpusMetrics._topic_answer()` guarda três registros em `last_topic_report`; `src/bot.py:TrendBot._present_topic_report()` mostra resumos, IDs e links vindos do CSV sem chamar o Ollama. `src/bot.py:TrendBot._with_video_links()` acrescenta links verificados às demais respostas com IDs citados.
- Assuntos associados usam menções textuais para selecionar vídeos e `assuntos_llm` para contar termos recorrentes por vídeo. `src/corpus_metrics.py:CorpusMetrics._associated_topic_answer()` não exige que o tema pertença às dez categorias de `src/genre_analysis.py`; as categorias ficam restritas à comparação exploratória de engajamento.
- Perguntas sobre quais criadores publicam ou falam mais sobre um tema usam `src/corpus_metrics.py:CorpusMetrics._creator_topic_answer()`. O tema é separado de expressões como "com mais frequência"; a contagem é por `IDPostagemFonte` distinto e agrupa criadores por `IDUsuarioFK`, com nome de usuário como alternativa. O filtro busca menções textuais ao tema como termo inteiro e não conclui que ele seja o assunto principal.
- Consultas sobre quem aparece em vídeos de um tema usam `src/corpus_metrics.py:CorpusMetrics._people_topic_answer()`. Nomes já preparados vêm de `src/video_facts.py:load_names()`; nas descrições sem cache, `src/video_facts.py:visible_names()` identifica apenas nomes ligados a verbos de apresentação ou ação visível. A resposta informa a cobertura e não usa Ollama durante a pergunta. `scripts/extrair_pessoas.py` continua disponível para ampliar a extração em lote; uma descrição alterada invalida seu cache. Em 2026-11-05, futebol selecionou 787 descrições e um lote experimental de seis levou 283,5 s em CPU.
- Diagnóstico opcional: `src/bot.py:TrendBot.ask()` registra rota, tempos, trechos, chamadas ao Ollama e motivo de resposta alternativa quando `TRENDBOT_DIAGNOSTICO=1`.
- `src/retriever.py:TrendRetriever.search()` combina até dois candidatos com correspondência lexical com a seleção semântica. Em 2026-11-04, a busca semântica sozinha perdeu o ID verificado `7629013107884444946` para desengasgo; a busca combinada o trouxe em primeiro lugar.
- `src/analytics.py:TrendAnalytics.answer()` é um caminho antigo separado, sem uso em `main.py`.
- `evaluation/perguntas_referencia.csv` inclui perguntas com IDs de fonte para recuperação e perguntas calculadas sem IDs de recuperação.
- No corpus selecionado de 2026-11-04, `classificacao_conteudo` e `hashtags_postagem` não têm valores preenchidos. Revalidar se o CSV mudar.

Updated: 2026-11-17
