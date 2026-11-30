# 📊 TrendBot-BR — Assistente Inteligente de Tendências do TikTok

**TrendBot-BR** é um assistente analítico baseado em **RAG (Retrieval-Augmented Generation)** projetado para analisar e responder a perguntas sobre tendências, áudios virais, hashtags, criadores e formatos de conteúdo do TikTok no Brasil.

O sistema opera com **modelos de linguagem locais (LLMs)** executados via [Ollama](https://ollama.ai/), garantindo privacidade, baixo custo e controle sobre a inferência, além de gerenciamento proativo de memória VRAM (GPU) e RAM.

---

## 🏗️ Arquitetura do Projeto

```
Trend-Bot/
├── benchmark/                      # Módulo de avaliação técnica e benchmarks
│   ├── benchmark.py                # Script de execução de testes de inferência e hardware
│   ├── perguntas_teste.json        # Perguntas de validação técnica padronizadas
│   └── reports/                    # Relatórios estruturados em Markdown (.md)
│
├── data/                           # Armazenamento de dados e bases vetoriais
│   ├── raw/                        # Dados brutos (ex: postagens_tiktok.csv)
│   ├── corpus_pesquisa_5000.csv    # Corpus de pesquisa selecionado (com métricas)
│   ├── cego/                       # Corpus e índice do modo cego (sem métricas; gerados localmente)
│   ├── chroma_ollama_db/           # Índice SQLite local com textos e embeddings (modo completo)
│   └── perguntas.txt               # Banco temático de perguntas para testes
│
├── docs/                           # Documentação e relatórios do projeto
│   ├── assets/                     # Diagramas e recursos visuais
│   │   └── trendbot_arquitetura_rag.png
│   ├── Métricas técnicas de avaliação.pdf
│   ├── projeto.docx
│   └── trendbot_exemplo_fluxo_rag.pdf
│
├── src/                            # Código-fonte modularizado
│   ├── __init__.py                 # Exportação do pacote
│   ├── bot.py                      # Orquestrador TrendBot (histórico + prompt)
│   ├── config.py                   # Configurações globais, paths e prompts
│   ├── ingestor.py                 # Pipeline de ETL, chunking e indexação vetorial
│   ├── memory.py                   # Gestão de VRAM GPU (NVIDIA) e RAM do sistema
│   ├── retriever.py                # Busca semântica MMR no índice SQLite
│   ├── blind_schema.py             # Modo cego: colunas permitidas e filtro de textos
│   ├── blind_corpus.py             # Modo cego: consultas ao corpus sem métricas
│   └── answer_log.py               # Modo cego: registro das respostas para verificação
│
├── .gitignore                      # Regras de exclusão do Git
├── main.py                         # Ponto de entrada da CLI interativa
├── requirements.txt                # Dependências do ecossistema Python
└── README.md                       # Documentação principal
```

---

## ⚙️ Pré-requisitos

1. **Python 3.10+**
2. **[Ollama](https://ollama.ai/)** instalado e em execução no endereço padrão `http://localhost:11434`.
3. **Modelos locais do Ollama** baixados:
   ```bash
   ollama pull llama3
   ollama pull nomic-embed-text
   ```
4. *(Opcional, recomendado)*: GPU NVIDIA com suporte a CUDA para aceleração de embeddings e inferência.

---

## 🚀 Instalação e Configuração

1. **Clone o repositório:**
   ```bash
   git clone https://github.com/devrennankaue/Trend-Bot.git
   cd Trend-Bot
   ```

2. **Crie e ative um ambiente virtual:**
   ```bash
   python3 -m venv meu_ambiente
   source meu_ambiente/bin/activate   # Linux/macOS
   # ou meu_ambiente\Scripts\activate # Windows
   ```

3. **Instale as dependências:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Prepare os dados:**
   - Coloque o arquivo de postagens em `data/raw/postagens_tiktok.csv`.
   - Gere o corpus do modo cego: `python scripts/gerar_corpus_cego.py`.
   - Na primeira execução, o sistema criará o índice SQLite em `data/cego/indice/` (modo cego) ou em `data/chroma_ollama_db/` (modo completo).

---

## 💻 Como Usar

### 1. Iniciar o Chatbot Interativo
Execute o ponto de entrada principal:
```bash
python main.py
```

O modo cego é o padrão: o TrendBot não tem acesso a visualizações, curtidas,
comentários, compartilhamentos nem engajamento, e responde perguntas de desempenho
como estimativa a partir do conteúdo. Para usar as métricas do CSV, rode
`python main.py --modo completo`. Detalhes em [`docs/modo-cego.md`](docs/modo-cego.md).

**Funcionalidades no chat:**
- Usa somente o modelo de geração `llama3`.
- **`sair`**, **`exit`** ou **`quit`**: Encerra a sessão e solicita ao Ollama que descarregue o modelo.

### 2. Executar o Benchmark Técnico
Para medir tempo de inferência, uso de RAM/VRAM, taxa de sucesso e gerar relatórios estruturados em Markdown:
```bash
python benchmark/benchmark.py
```

Os resultados serão gravados em:
* `benchmark/reports/benchmark_report_YYYYMMDD_HHMMSS.md` (relatório individual estruturado com histórico imutável)
* `benchmark/reports/latest.md` (atalho para a última execução)

---

## 🧠 Detalhes Técnicos

- **Modelo de Embeddings:** `nomic-embed-text`, executado localmente pelo Ollama.
- **Índice:** arquivo SQLite local com textos, metadados e vetores; não usa ChromaDB.
- **Estratégia de Recuperação:** `MMR` (*Maximal Marginal Relevance*) com $k=4$ e $\text{fetch\_k}=25$, evitando redundância de vídeos na mesma resposta.
- **Gerenciamento de memória:** descarregamento de modelos pelo Ollama (`keep_alive: 0`) e coleta de lixo Python.
