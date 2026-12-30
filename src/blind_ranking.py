"""Ranking e duelos do modo cego: a LLM estima quais vídeos têm mais visualizações.

A LLM lê só cartões de conteúdo, sem ID (o ID do TikTok revela a data), sem link, sem
nome do criador e sem frases que citem números de audiência. Os vídeos chegam a ela em
ordem de sorteio fixo. Nada aqui lê métricas.
"""
import hashlib
import json
import re
import unicodedata
from typing import Dict, List, Optional

from .lexical_scope import GENERIC, REQUEST_WORDS, without_request

BATCH_SIZE = 8
DEFAULT_TOP = 10
MAX_TOP = 20

METRICS = (
    (re.compile(r"\bcurtid|\blikes?\b"), "curtidas"),
    (re.compile(r"\bcomentad|\bcomentario"), "comentários"),
    (re.compile(r"\bcompartilh"), "compartilhamentos"),
    (re.compile(r"\bsalv[oa]s?\b|\bsalvament"), "salvamentos"),
    (re.compile(r"\bengaj"), "engajamento"),
)
_MOST = (r"(?:\b(?:mais|(?:maior|maiores)(?:\s+(?:numero|quantidade|total))?(?:\s+de)?)\s+"
         r"(?:vist[oa]s?|assistid[oa]s?|visualizad[oa]s?|visualizac\w*|views|plays|curtid[oa]s?|"
         r"likes|comentad[oa]s?|comentarios|compartilhad[oa]s?|compartilhamentos|salv[oa]s?|"
         r"salvamentos|engajad[oa]s?|engajamento|vira(?:l|is)|viraliz\w*|popular(?:es)?|bomb(?:ou|aram))\b|"
         r"\b(?:viraliz(?:ou|aram)|bomb(?:ou|aram))\s+mais\b)")
_LIST_REQUEST = re.compile(
    r"\b(?:ranking|top\s*\d+)\b.*" + _MOST + r"|" + _MOST + r".*\b(?:ranking|top\s*\d+)\b|"
    r"\bvideos\b.*" + _MOST + r"|" + _MOST + r".*\bvideos\b|"
    r"\b(?:qual|o)\s+(?:\w+\s+){0,3}video\b.*" + _MOST + r"|\b(?:os|as)\s+\d+\s+" + _MOST)
_NUMBER_WORDS = {"dois": 2, "tres": 3, "cinco": 5, "dez": 10, "quinze": 15, "vinte": 20}
# Perguntas de análise ou de dica, que não pedem uma lista de vídeos.
_NOT_A_LIST = re.compile(
    r"\b(?:qual|quais|que)\s+(?:\w+\s+){0,2}(?:criador\w*|musicas?|audios?|hashtags?|tipos?|temas?|"
    r"assuntos?|formatos?)\b|\b(?:em comum|como|por\s*que|o que|meu|gravar|preciso|devo)\b|"
    r"\b(?:do )?que (?:os?|as?|de|em|videos?)\b")
_NUMBER = re.compile(r"\btop\s*(\d{1,3})\b|\b(\d{1,3})\s+(?:\w+\s+)?videos\b|"
                     r"\b(?:os|as|dos|das|ranking de|lista de)\s+(\d{1,3})\s+(?:\w+\s+)?mais\b")
_METRIC_WORDS = re.compile(
    _MOST + r"|\b(?:numero|quantidade|total|visualizac\w*|views|plays|curtidas|comentarios|"
            r"compartilhamentos|salvamentos|engajamento)\b")
# Palavras curtas e de tempo que sobram em volta do assunto.
_FILLER = set("a o as os e de do da dos das em no na nos nas um uma com que me la ai pra pro para por ate "
              "mes semana ano dia deste desse desta dessa cego".split())
# O pedido ("faça um ranking dos 10...") vem antes destas palavras; o assunto vem depois.
_SUBJECT_START = re.compile(r"\b(?:videos?|ranking|top\s*\d+|lista)\b")


# Menções a audiência em textos do criador ("bateu 1 milhão de views"): saem do cartão.
_AUDIENCE = (r"(?:visualiza\w*|views?|plays?|curtid\w*|likes?|seguidor\w*|compartilhament\w*|"
             r"coment[aá]rios?|salvament\w*|inscritos)")
_AUDIENCE_NUMBER = re.compile(
    r"\d[\d.,]*\s*(?:mil|milh\w*|bilh\w*|k|mi|m)?\s*(?:de\s+)?" + _AUDIENCE + r"\b|"
    r"\b(?:mil|milh[aã]o|milh[oõ]es|milhares|bilh\w*)\s+(?:de\s+)?" + _AUDIENCE + r"\b|"
    r"\d[\d.,]*\s*%\s*(?:de\s+)?(?:taxa\s+de\s+)?engaj\w*|engaj\w*\s+de\s+\d[\d.,]*%?", re.IGNORECASE)
_VIRAL = re.compile(r"#?\bvira(?:l|is|liz\w*)\w*|\bbomb(?:ou|ando)\b", re.IGNORECASE)
_HANDLE = re.compile(r"@[\w.]+")
_LINK = re.compile(r"https?://\S+")


def plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def draw_key(video_id: str, salt: str = "") -> str:
    """Chave de sorteio: ordem fixa que só depende do ID, nunca do desempenho."""
    return hashlib.sha256(f"ranking-cego:{salt}:{video_id}".encode("utf-8")).hexdigest()


def parse_request(question: str) -> Optional[Dict]:
    """Reconhece "10 vídeos de comida mais vistos", "top 5 de novela mais vistos" etc."""
    normalized = plain(without_request(question))
    if not _LIST_REQUEST.search(normalized) or _NOT_A_LIST.search(normalized):
        return None
    number = _NUMBER.search(normalized)
    if number:
        top = int(next(group for group in number.groups() if group))
    else:
        word = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")\s+(?:\w+\s+)?(?:videos|mais)\b", normalized)
        single = not re.search(r"\b(?:videos|ranking|lista|os|as)\b", normalized)  # "qual o vídeo mais visto?"
        top = _NUMBER_WORDS[word.group(1)] if word else 1 if single else DEFAULT_TOP
    metric = next((name for pattern, name in METRICS if pattern.search(normalized)), "visualizações")
    return {"top": max(1, min(MAX_TOP, top)), "metric": metric, "topic": topic_of(normalized)}


def topic_of(normalized: str) -> str:
    """Assunto do pedido: o que vem depois de "sobre"; sem "sobre", o que acompanha "vídeos"."""
    text = _METRIC_WORDS.sub(" | ", normalized)
    about = re.search(r"\bsobre\s+(?:o tema\s+|o assunto\s+)?([^|,.;:?!]+)", text)
    starts = list(_SUBJECT_START.finditer(text))
    options = [about.group(1)] if about else []
    if starts:
        options.append(text[starts[-1].end():])
    options.append(text)  # "de futebol, quais os 10 mais vistos?"
    for option in options:
        words = [word for word in re.findall(r"[a-z0-9#]+", option)
                 if word not in REQUEST_WORDS and word not in _NUMBER_WORDS and word not in _FILLER]
        if any(len(word) >= 2 and not word.isdigit() and word not in GENERIC for word in words):
            return " ".join(words)
    return ""


def hide_audience(text: str) -> str:
    text = _LINK.sub("", text or "")
    text = _HANDLE.sub("@perfil", text)
    text = _AUDIENCE_NUMBER.sub("[…]", text)
    return " ".join(_VIRAL.sub("", text).split())


def audience_clues(text: str) -> List[str]:
    """O que não pode chegar à LLM: números de audiência, links ou nomes de perfil."""
    found = [match.group(0) for pattern in (_AUDIENCE_NUMBER, _VIRAL, _LINK)
             for match in pattern.finditer(text)]
    return found + [handle for handle in _HANDLE.findall(text) if handle.rstrip(".") != "@perfil"]


def card_text(row: Dict[str, str], value) -> str:
    """Cartão curto do vídeo, só com conteúdo. Não leva ID, data, link nem criador."""
    def clean(field, size):
        text = hide_audience(value(row, field).replace("\\n", " "))
        return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "…"

    lines = []
    summary = clean("resumo", 220) or clean("descricaoVideo", 220)
    for label, text in (("Conteúdo", summary), ("Legenda", clean("postagem", 130)),
                        ("Início da fala", clean("transcricaoVideo", 90))):
        if text:
            lines.append(f"{label}: {text}")
    song = clean("nomeMusica", 60)
    # "som original - g1" revelaria o criador.
    if song and value(row, "originalMusica") != "1" and not re.search(r"\b(?:original|sonido)\b", plain(song)):
        lines.append(f"Música: {song}")
    duration = value(row, "duracaoVideo")
    if duration:
        lines.append(f"Duração: {duration} s")
    return "\n".join(lines)


PLACES = ("primeiro", "segundo", "terceiro", "quarto")


def places_for(top: int, groups: int) -> int:
    """Quantos vídeos escolher por grupo, para sobrar um pouco além do tamanho da lista."""
    return max(2, min(len(PLACES), -(-top // max(1, groups)) + 1))


def pick_prompt(cards: List[str], metric: str, places: int) -> str:
    """Pede os mais fortes do grupo. Dar nota a cada vídeo não serve: o modelo pequeno
    repete a mesma nota para todos."""
    blocks = "\n\n".join(f"[{number}]\n{card}" for number, card in enumerate(cards, 1))
    form = ", ".join(f'"{place}": número' for place in PLACES[:places])
    return (f"Estes são {len(cards)} vídeos do TikTok no Brasil, numerados de 1 a {len(cards)}. Você não "
            f"sabe o desempenho deles. Estime, só pelo conteúdo, quais devem ter mais {metric}.\n\n"
            f"{blocks}\n\nCompare os {len(cards)} vídeos e escolha os {places} que devem ter mais {metric}, "
            f"do maior para o menor, sem repetir. Responda só com JSON no formato {{{form}}}.\nJSON:")


def pick_schema(size: int, places: int) -> Dict:
    keys = list(PLACES[:places])
    choice = {"type": "integer", "enum": list(range(1, size + 1))}
    return {"type": "object", "properties": {key: choice for key in keys}, "required": keys}


def parse_picks(answer: str, size: int, places: int) -> List[int]:
    """Posições escolhidas (a partir de 0), da melhor para a pior, sem repetição."""
    picks = []
    for place in PLACES[:places]:
        match = re.search(rf'"{place}"\s*:\s*"?(\d{{1,2}})\b', answer or "")
        index = int(match.group(1)) - 1 if match else -1
        if 0 <= index < size and index not in picks:
            picks.append(index)
    return picks


def duel_prompt(first: str, second: str, metric: str = "visualizações") -> str:
    return ("Compare dois vídeos do TikTok no Brasil. Você não sabe o desempenho deles. "
            f"Estime, só pelo conteúdo, qual teve mais {metric}.\n\n"
            f"[A]\n{first}\n\n[B]\n{second}\n\n"
            'Responda só com JSON no formato {"escolha": "A"} ou {"escolha": "B"}.\nJSON:')


DUEL_SCHEMA = {"type": "object", "properties": {"escolha": {"type": "string", "enum": ["A", "B"]}},
               "required": ["escolha"]}


def parse_duel(answer: str) -> Optional[str]:
    try:
        choice = json.loads(answer).get("escolha")
    except (ValueError, AttributeError):
        match = re.search(r'escolha"?\s*:\s*"?([AB])\b', answer or "")
        choice = match.group(1) if match else None
    return choice if choice in ("A", "B") else None
