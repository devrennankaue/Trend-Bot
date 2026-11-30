"""Definição do modo cego: colunas permitidas e filtro de textos que revelam desempenho.

No modo cego, o TrendBot não tem acesso a visualizações, curtidas, comentários,
compartilhamentos, salvamentos, taxa de engajamento nem às datas de coleta dessas
métricas. A lista de colunas é uma lista branca: uma coluna nova no CSV original
só entra no corpus cego se for acrescentada aqui de forma explícita.
"""
import hashlib
import re
import unicodedata
from typing import List, Tuple

FILTER_VERSION = "1"

# Colunas copiadas para o corpus cego. Todas existem antes ou no momento da
# publicação, ou descrevem o conteúdo do vídeo.
ALLOWED_COLUMNS = (
    "IDPostagemFonte",
    "URL",
    "dataPublicacao",
    "duracaoVideo",
    "postagem",
    "transcricaoVideo",
    "descricaoVideo",
    "resumo",
    "analiseVideo",
    "assuntos_llm",
    "nomeMusica",
    "autorMusica",
    "originalMusica",
    "IDUsuarioFK",
    "usuario_nome",
    "usuario_apelido",
    "nomeIdioma",
)

# Textos gerados por modelo depois da coleta: frases avaliativas são removidas.
GENERATED_TEXT_COLUMNS = ("descricaoVideo", "resumo")
# Textos escritos pelo criador: mantidos, mas frases suspeitas vão para a auditoria.
CREATOR_TEXT_COLUMNS = ("postagem", "transcricaoVideo", "analiseVideo")
CREATOR_COLUMNS = ("IDUsuarioFK", "usuario_nome", "usuario_apelido")

# Nomes de colunas que nunca podem aparecer no corpus cego.
FORBIDDEN_COLUMN_PATTERN = re.compile(
    r"(curtid|coment|compartilh|plays?|salvament|impress|alcance|interac|engaj|"
    r"dataVisita|dataColeta|IDPostagemCurtidas|qtd_comentarios|numeroAvaliacoes)",
    re.IGNORECASE,
)

_EVALUATIVE = re.compile(
    r"\bvira(?:l|is|liz\w*)\b|\bviraliz\w*|\bapelo\b|\bpotencia(?:l|is|liz\w*)\b|"
    r"\brelevancia\b|\bcapacidade de\b|\bsucesso\b|\bengaj\w*|\balcance\b|"
    r"\bpopularidade\b|\bvisualizac\w*|\bviews?\b|\bcurtid\w*|\blikes?\b|"
    r"\bcompartilhament\w*|\bem alta\b|\bbomb(?:ou|ando|ar)\b|\bhit\b|\btrending\b"
)
_APPEAL_CLAUSE = re.compile(
    r"^(?:o|seu|esse|este)\s+apelo(?:\s+viral)?(?:\s+do\s+video)?\s+"
    r"(?:reside|esta|vem|se\s+da|se\s+deve|e\s+impulsionado|e\s+garantido)\s+"
    r"(?:principalmente\s+)?(?:na|no|nas|nos|em|pela|pelo|pelas|pelos|por|a|ao)?\s*",
)
_TRAILING_CLAUSE = re.compile(
    r",\s*(?:o\s+que|que|gerando|aumentando|potencializando|atraindo|incentivando|"
    r"contribuindo|favorecendo|tornando|ampliando)\b|"
    r"\s+e\s+(?:aumenta\w*|contribu\w*|favorec\w*|potencializ\w*|amplia\w*)\b"
)
_CREATOR_FLAG = re.compile(
    r"\b\d[\d.,]*\s*(?:k|mil|mi|m|milh\w+)?\s*(?:de\s+)?"
    r"(?:visualizac\w*|views?|curtid\w*|likes?|seguidores|compartilhament\w*)\b|"
    r"\bvira(?:l|lizou|lizar)\b"
)
_ABBREVIATION = re.compile(r"\b(Jr|Sr|Sra|Dr|Dra|Prof|Profa|Sto|Sta)\.", re.IGNORECASE)


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def clean_value(value) -> str:
    value = (value or "").strip()
    return "" if value.upper() in {"NULL", "NAN", "NONE"} else value


def forbidden_columns(columns) -> List[str]:
    """Colunas presentes que não pertencem à lista branca ou parecem métricas."""
    return [column for column in columns
            if column not in ALLOWED_COLUMNS or FORBIDDEN_COLUMN_PATTERN.search(column)]


def split_sentences(text: str) -> List[str]:
    protected = _ABBREVIATION.sub(lambda match: match.group(1) + "<dot>", " ".join(text.split()))
    return [sentence.replace("<dot>", ".").strip()
            for sentence in re.split(r"(?<=[.!?])\s+", protected) if sentence.strip()]


def is_evaluative(text: str) -> bool:
    return bool(_EVALUATIVE.search(normalize(text)))


def _salvage(sentence: str):
    """Tenta guardar a parte descritiva de uma frase avaliativa."""
    normalized = normalize(sentence)
    appeal = _APPEAL_CLAUSE.match(normalized)
    if appeal:
        remainder = sentence[appeal.end():].strip(" .")
        cut = _TRAILING_CLAUSE.search(normalize(remainder))
        if cut:
            remainder = remainder[:cut.start()].strip(" ,.")
        if len(remainder) >= 15 and not is_evaluative(remainder):
            return f"Elementos destacados na descrição: {remainder}."
        return None
    cut = _TRAILING_CLAUSE.search(normalized)
    if cut:
        head = sentence[:cut.start()].strip(" ,.")
        if len(head) >= 25 and not is_evaluative(head):
            return head + "."
    return None


def sanitize_outcome_text(text: str, salvage: bool = True) -> Tuple[str, List[Tuple[str, str, str]]]:
    """Remove frases que julgam desempenho de textos gerados por modelo.

    Retorna o texto limpo e uma lista de (ação, frase original, resultado), em que
    ação é "removida" ou "aproveitada".
    """
    kept = []
    changes = []
    for sentence in split_sentences(clean_value(text)):
        if not is_evaluative(sentence):
            kept.append(sentence)
            continue
        rescued = _salvage(sentence) if salvage else None
        if rescued:
            kept.append(rescued)
            changes.append(("aproveitada", sentence, rescued))
        else:
            changes.append(("removida", sentence, ""))
    return " ".join(kept), changes


def sanitize_topics(labels: str) -> Tuple[str, List[str]]:
    """Filtra rótulos de assuntos_llm ("id: rótulo || id: rótulo") que julgam desempenho."""
    kept, removed = [], []
    for label in clean_value(labels).split("||"):
        label = label.strip()
        if not label:
            continue
        (removed if is_evaluative(label) else kept).append(label)
    return " || ".join(kept), removed


def creator_flags(text: str) -> List[str]:
    """Frases do criador que citam números de desempenho; ficam no texto e vão para revisão."""
    return [sentence for sentence in split_sentences(clean_value(text))
            if _CREATOR_FLAG.search(normalize(sentence))]


def pseudonym(creator_id: str, handle: str) -> str:
    key = clean_value(creator_id) or normalize(clean_value(handle))
    if not key:
        return ""
    return "criador_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
