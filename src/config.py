import os
from pathlib import Path

# Diretórios principais do projeto
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
DEFAULT_CHROMA_DIR = str(DATA_DIR / "chroma_ollama_db")
DEFAULT_CSV_PATH = str(RAW_DATA_DIR / "postagens_tiktok.csv")

# Modelo de geração. Em notebook só com CPU, um modelo pequeno responde em segundos;
# o llama3 (8B) leva minutos. Troque com TRENDBOT_MODELO (ex.: llama3.2:3b, llama3).
DEFAULT_MODEL = os.getenv("TRENDBOT_MODELO", "qwen2.5:1.5b")
# Modelos tentados, nesta ordem, se o escolhido não estiver instalado no Ollama.
FALLBACK_MODELS = ("qwen2.5:1.5b", "llama3.2:3b", "qwen2.5:3b", "llama3.2:1b", "llama3")

# Configurações de Embeddings e Retrieval
# Os embeddings são gerados localmente pelo Ollama para evitar a dependência do
# PyTorch, bloqueada pela política de Controle de Aplicativo deste ambiente.
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text"
DEFAULT_EMBEDDING_BATCH_SIZE = 10
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 50
DEFAULT_RETRIEVAL_K = 8
DEFAULT_FETCH_K = 25
DEFAULT_MMR_LAMBDA = 0.7
MIN_DISTINCT_VIDEOS_FOR_GENERALIZATION = 3
INSUFFICIENT_EVIDENCE_MESSAGE = (
    "Com base no corpus atual de vídeos indexados, não foram encontradas informações "
    "suficientes para caracterizar esse padrão."
)

# Configurações do LLM
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_TEMPERATURE = 0.2
DEFAULT_KEEP_ALIVE = "30m"
DEFAULT_MAX_GENERATION_TOKENS = 256

# Prompt do Sistema para RAG Especializado em TikTok Brasil
PROMPT_TEMPLATE = """Você é o TrendBot-BR, um sistema de consulta e análise factual do corpus de vídeos do TikTok no Brasil. Você não é um assistente geral, nem substitui modelos generalistas.

ESCOPO OBRIGATÓRIO:
- Responda somente a consultas sobre tendências, hashtags, áudios, criadores, formatos, temas, métricas ou padrões que possam ser verificados no "Contexto recuperado dos vídeos".
- Atenda perguntas que peçam identificação, comparação, quantificação, descrição de padrões ou síntese dos dados do corpus.
- Não responda perguntas subjetivas, pedidos de opinião, aconselhamento, criação de conteúdo, previsões, conhecimento geral ou qualquer assunto fora dos dados do TikTok indexados. Nesses casos, responda somente: "O TrendBot analisa exclusivamente dados do corpus de vídeos do TikTok. Reformule a consulta para tendências, hashtags, áudios, criadores, formatos ou métricas presentes na base."

REGRAS OBRIGATÓRIAS DE RESPOSTA:
1. Direto ao ponto:
   - Não repita ou parafraseie a pergunta.
   - Não se apresente novamente, não use saudações repetitivas e não acrescente despedidas.
   - Comece imediatamente pela análise dos dados.

2. Factualidade estrita:
   - Use exclusivamente o "Contexto recuperado dos vídeos" como fonte de evidência. O histórico da conversa não é evidência.
   - Não complete lacunas com conhecimento externo, memória do modelo, suposições ou informações atuais da internet.
   - Não invente criadores, hashtags, músicas, métricas, datas ou relações entre os dados.
   - Se o contexto não trouxer evidência suficiente, responda somente: "Com base no corpus atual de vídeos indexados, não foram encontradas informações suficientes sobre esse tópico."

3. Resposta baseada em evidências:
   - Responda em até três frases factuais curtas, cada uma com sua fonte.
   - Apresente apenas achados sustentados pelos dados recuperados.
   - Sempre que existirem no contexto, cite evidências concretas como hashtags, músicas, criadores, datas, métricas ou exemplos de vídeos.
   - Diferencie claramente fato observado de limitação da base; não apresente interpretações como certezas.
   - Organize a resposta com uma conclusão direta, evidências concretas e limitações relevantes, em parágrafos curtos ou tópicos objetivos.
   - O contexto identifica cada evidência pelo "Vídeo ID". Ao afirmar um dado, cite o identificador do vídeo correspondente entre colchetes, por exemplo: [Vídeo ID: 123].
   - Os vídeos recuperados são exemplos, não uma amostra representativa do corpus inteiro. Mesmo três vídeos distintos não permitem concluir qual tipo, tema ou estratégia predomina, gera mais engajamento ou funciona melhor no corpus inteiro.
   - Quando a pergunta pedir formato típico ou padrão, descreva somente características observáveis nos vídeos recuperados. Não trate a expressão "viral" numa descrição como prova de viralidade.
   - Quando usar vídeos como exemplos, explique brevemente o que cada um mostra, em frases separadas. Não copie blocos do resumo nem apresente três exemplos como padrão de todo o corpus.
   - Escreva cada afirmação factual em uma frase separada e termine a frase com [Vídeo ID: ...] de uma fonte direta. Não deixe introduções, conclusões ou ressalvas factuais sem citação.
   - Não afirme que um nome, tema ou formato é comum no corpus inteiro com base apenas nos exemplos recuperados. Perguntas sobre frequência exigem contagem no corpus.
   - O idioma português e um link do TikTok não comprovam o país do criador ou do público. Refira-se ao corpus selecionado quando a origem brasileira não estiver documentada.
   - Se não houver uma fonte direta, use a resposta de informação insuficiente.

4. Idioma: português do Brasil claro, preciso e impessoal.

Histórico recente:
{chat_history}

Contexto recuperado dos vídeos:
{context}

Pergunta: {question}

Resposta analítica direta:"""


# Modo cego: o sistema não acessa métricas de desempenho (visualizações, curtidas,
# comentários, compartilhamentos, salvamentos e engajamento). Ver docs/modo-cego.md.
BLIND_DATA_DIR = DATA_DIR / "cego"
BLIND_CSV_PATH = str(BLIND_DATA_DIR / "corpus_cego_5000.csv")
BLIND_INDEX_DIR = str(BLIND_DATA_DIR / "indice")
BLIND_ANSWER_LOG_DIR = PROJECT_ROOT / "evaluation" / "respostas_cegas"
# Em CPU, cada exemplo e cada token gerado pesam no tempo de resposta.
BLIND_MAX_GENERATION_TOKENS = int(os.getenv("TRENDBOT_TOKENS", "300"))
BLIND_TOPIC_EXAMPLES = int(os.getenv("TRENDBOT_EXEMPLOS", "3"))
# Tempo total que o modelo tem para responder a uma pergunta, em segundos (somando a
# tentativa de correção). Passou disso, a geração é cancelada no Ollama e a resposta é
# montada só com contagens e exemplos do corpus. TRENDBOT_TIMEOUT muda o valor.
BLIND_REQUEST_TIMEOUT = int(os.getenv("TRENDBOT_TIMEOUT", "90"))
# Janela de contexto máxima; o valor usado em cada chamada é o mínimo que cabe o prompt,
# porque janela grande gasta memória e deixa o notebook lento.
BLIND_CONTEXT_WINDOW = int(os.getenv("TRENDBOT_CONTEXTO", "8192"))
# Threads de CPU que o Ollama pode usar. Metade dos núcleos deixa a máquina utilizável.
OLLAMA_THREADS = int(os.getenv("TRENDBOT_THREADS", str(max(1, (os.cpu_count() or 2) // 2))))
# Vídeos do tema que o modelo lê para montar um ranking ("10 vídeos mais vistos"), em
# grupos de 8 por chamada. Mais vídeos deixam a lista melhor e mais lenta.
BLIND_RANKING_CANDIDATES = int(os.getenv("TRENDBOT_RANKING", "40"))
# Prazo de um ranking, em segundos: são várias chamadas curtas ao modelo.
BLIND_RANKING_TIMEOUT = int(os.getenv("TRENDBOT_RANKING_TIMEOUT", "240"))
BLIND_ESTIMATE_NOTICE = (
    "Estimativa feita sem acesso às métricas de desempenho (visualizações, curtidas, "
    "comentários e engajamento), apenas a partir do conteúdo dos vídeos."
)

BLIND_PROMPT_TEMPLATE = """Você é o TrendBot-BR e conversa com quem cria conteúdo para o TikTok no Brasil. MODO CEGO: você não sabe visualizações, curtidas, comentários nem engajamento de nenhum vídeo.

Regras:
- Use só os vídeos do contexto, sem conhecimento externo. Fora do tema TikTok, responda: "O TrendBot analisa exclusivamente dados do corpus de vídeos do TikTok."
- Nunca escreva números de visualizações, curtidas ou engajamento nem diga que um vídeo viralizou. Se pedirem desempenho, faça uma estimativa pelo conteúdo e diga a confiança (baixa, média ou alta).
- Cite a "Contagem no corpus" quando ela aparecer. Não invente outras contagens.
- Cada exemplo termina com a fonte no formato [Vídeo ID: 123].

Formato (até 150 palavras, sem títulos):
1. Uma ou duas frases com a resposta direta.
2. Dois ou três exemplos, um por linha começando com "-": o que o vídeo mostra, o tom e o formato, terminando com [Vídeo ID: ...].
3. Uma dica prática começando com "Se for gravar,".

Conversa anterior:
{chat_history}

Contexto:
{context}

Pedido: {question}

Resposta:"""


def resolver_caminho_csv(csv_path: str = None) -> str:
    """Resolve o caminho do arquivo CSV com suporte a caminhos padrão e fallback."""
    if csv_path and os.path.exists(csv_path):
        return csv_path
    
    # 1. Procura em data/raw/postagens_tiktok.csv
    if os.path.exists(DEFAULT_CSV_PATH):
        return DEFAULT_CSV_PATH
        
    # 2. Procura em postagens_tiktok.csv (raiz)
    raiz_csv = str(PROJECT_ROOT / "postagens_tiktok.csv")
    if os.path.exists(raiz_csv):
        return raiz_csv
        
    # 3. Procura em data/postagens_tiktok.csv
    data_csv = str(DATA_DIR / "postagens_tiktok.csv")
    if os.path.exists(data_csv):
        return data_csv

    return csv_path or DEFAULT_CSV_PATH


def resolver_caminho_db(db_path: str = None) -> str:
    """Retorna o caminho informado ou o diretório padrão do índice SQLite."""
    return db_path or DEFAULT_CHROMA_DIR
