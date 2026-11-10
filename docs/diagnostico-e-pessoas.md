# Diagnóstico e identificação de pessoas

## Medir uma pergunta

No PowerShell, ative o diagnóstico antes de iniciar o bot:

```powershell
$env:TRENDBOT_DIAGNOSTICO = '1'
python .\main.py
```

Depois de cada resposta, uma linha `[Diagnóstico]` mostra a rota escolhida e o
tempo total. Para perguntas RAG, ela também mostra o tempo da busca, o número
de trechos e vídeos distintos recuperados, as chamadas ao Ollama e o motivo
de eventual resposta alternativa. Para consultas calculadas no CSV, a rota é
`corpus_metrics`; quando aplicável, `matched_videos` indica quantos vídeos
foram encontrados. O número de IDs exibidos na resposta pode ser menor que o
número de trechos recuperados.

Perguntas sobre assuntos associados aceitam um tema escrito pelo usuário.
Elas procuram menções no corpus e mostram termos recorrentes nos rótulos
`assuntos_llm` dos vídeos encontrados. Esses rótulos cobrem somente parte do
CSV e são automáticos. A busca por menções não reconhece todas as
paráfrases de um tema e não prova que ele seja o assunto principal do vídeo.

## Apresentação das fontes

Quando uma resposta cita IDs de vídeos, o TrendBot procura os links desses IDs
no CSV selecionado e os apresenta para conferência. Respostas calculadas podem
acrescentar uma breve descrição dos vídeos citados, sem mudar a métrica.
Não gera links a partir de um ID isolado. Perguntas abertas sobre um tema mostram
a quantidade de vídeos com menção textual e três exemplos entre os mais vistos,
com resumos, IDs e links do CSV. Essa rota não chama o Llama; a resposta não
depende da geração local de texto. Uma contagem do corpus e três exemplos não
demonstram que esses exemplos representem todos os vídeos do tema.

## Preparar nomes das descrições visuais

Perguntas como “Quem costuma aparecer nos vídeos sobre futebol?” precisam
analisar todos os vídeos pertinentes. Isso não ocorre durante a conversa.
Prepare os nomes antes, com o Ollama em execução:

```powershell
python .\scripts\extrair_pessoas.py --tema futebol
```

Para medir somente um lote antes de continuar:

```powershell
python .\scripts\extrair_pessoas.py --tema futebol --limite-lotes 1
```

O script salva o resultado de cada lote em
`data/chroma_ollama_db/video_facts.sqlite`. Executá-lo novamente retoma as
descrições pendentes. Esse banco é local, ignorado pelo Git e separado do
índice de embeddings. Se a descrição de um vídeo mudar, o registro antigo é
desconsiderado e precisa ser extraído novamente. Use `--todos` para preparar
todo o corpus. O lote padrão contém duas descrições; `--tamanho-lote` permite
ajustá-lo. A extração pode demorar, especialmente em CPU.

Os nomes são aceitos apenas se aparecerem literalmente na descrição visual.
Isso reduz invenções do modelo, mas não comprova a identidade por imagem. A
resposta informa a cobertura e não apresenta uma contagem geral enquanto
faltarem descrições do tema.
