"""Busca lexical no corpus inteiro, ponderada pela raridade de cada termo da pergunta.

No modo cego, ela escolhe os vídeos que a LLM analisa. Um termo raro na base (como
"libertadores", "jetski" ou "capcutpioneer") define o recorte; termos comuns ("humor",
"aparece") só ordenam os vídeos dentro dele. Não usa métricas de desempenho.
"""
import math
import re
import unicodedata
from typing import Dict, List, Optional, Sequence

MAIN_FIELDS = ("resumo", "postagem", "assuntos_llm", "nomeMusica", "autorMusica")
OTHER_FIELDS = ("descricaoVideo", "transcricaoVideo")

# Palavras da pergunta que não identificam assunto.
GENERIC = {
    "que", "qual", "quais", "quem", "como", "onde", "quando", "porque", "por", "para", "pra", "com",
    "sem", "sobre", "entre", "uma", "umas", "uns", "dos", "das", "nos", "nas", "pelo", "pela", "pelos",
    "pelas", "num", "numa", "mais", "menos", "muito", "muita", "muitos", "muitas", "esse", "essa", "esses",
    "essas", "este", "esta", "isso", "isto", "aquele", "aquela", "outro", "outra", "outros", "outras",
    "ser", "sao", "esta", "estao", "tem", "tipo", "tipos", "video", "videos", "tiktok", "brasil",
    "brasileiro", "brasileira", "brasileiros", "brasileiras", "criador", "criadores", "usuario", "usuarios",
    "pessoas", "conteudo", "conteudos", "tema", "temas", "assunto", "assuntos", "topico", "topicos",
    "aparece", "aparecem", "aparecer", "costuma", "costumam", "fala", "falam", "falando", "falar",
    "fazendo", "fazem", "faz", "fazer", "usa", "usam", "usado", "usados", "usando", "existe", "existem",
    "formato", "formatos", "tipico", "tipica", "comum", "comuns", "geral", "forma", "formas", "maneira",
    "viral", "virais", "viralizou", "viralizaram", "viralizar", "trend", "trends", "tendencia",
    "tendencias", "funciona", "funcionam", "retratado", "retratada", "retratados", "reagem", "reage",
    "comentam", "comenta", "dizem", "diz", "tom", "hashtag", "hashtags", "musica", "musicas", "audio",
    "audios", "som", "sons", "junto", "juntos", "associado", "associados", "relacionado", "relacionados",
    "diferenca", "diferencas", "compara", "comparar", "alem", "contexto", "contextos", "principal",
    "dataset", "corpus", "base", "dados", "and", "the", "nao", "sim", "seu", "sua", "seus", "suas",
    # Pedidos de dica: dizem o que a pessoa quer fazer, não o assunto.
    "eu", "meu", "minha", "meus", "minhas", "voce", "voces", "gente", "posso", "pode", "podem",
    "poderia", "devo", "deve", "devem", "deveria", "quero", "queria", "preciso", "usar", "colocar",
    "gravar", "grava", "criar", "cria", "postar", "posta", "publicar", "montar", "editar", "escolher",
    "dica", "dicas", "ideia", "ideias", "sugestao", "sugestoes", "sugere", "sugerir", "recomenda",
    "recomendar", "recomendacao", "melhor", "melhores", "bom", "boa", "bons", "boas", "legal", "agora",
    "hoje", "momento", "atual", "atuais", "ultimamente", "algum", "alguma", "alguns", "algumas",
    "coisa", "coisas", "ter", "estar", "vai", "vou", "ficar", "fica", "seria", "sera", "ainda",
    # Desempenho: o modo cego não tem esses números, então não definem assunto.
    "view", "views", "visualizacao", "visualizacoes", "curtida", "curtidas", "like", "likes",
    "engajamento", "alcance", "sucesso", "bomba", "bombar", "bombam", "viraliza", "viralizam",
    "vistos", "vistas", "assistidos", "assistidas", "ranking", "top",
}

# Verbos e fórmulas de pedido: dizem o que a pessoa quer que o bot faça, nunca o assunto.
REQUEST_WORDS = set("""
    faz faze fazer fizer facam facamos liste listar lista listagem mostre mostra mostrar mostram mostrando
    monte monta montar monte crie cria criar gere gera gerar quero queria queremos gostaria traga traz trazer
    diga diz dizer fale fala conte conta contar apresente apresenta apresentar exiba exibir elabore elaborar
    organize organizar ordene ordenar ordenado ordenados classifique classificar classificacao indique indicar
    aponte apontar encontre encontrar ache achar busque buscar procure procurar pesquise pesquisar retorne
    retornar devolva devolver manda mande mandar passe passa passar veja ver saber calcule calcular rankeie
    ranqueie rankear ranquear ranking rank top consegue conseguiria poderia favor obrigado obrigada mim entao
    colocacao ordem crescente decrescente maior maiores menor primeiro primeiros principais foi foram teve
    tiveram tem tenham possui possuem recebeu receberam aqui
    resuma resumo resumir explique explica explicar analise analisar comente texto pergunta
""".split())
GENERIC |= REQUEST_WORDS
# "faça" perde o cedilha na normalização e viraria "faca". No começo da frase, "faca um..."
# sem cedilha também é pedido; em "vídeos de faca", é o assunto.
_DO_IT = re.compile(r"\bfaça\w*|^\W*(?:(?:oi|ol[aá]|bot|trendbot|agora|por favor|me|pode)\W+)*faca\s+(?=(?:um|uma|uns|umas|o|os|a|as|me|pra|para|esse|essa)\b)", re.IGNORECASE)


def without_request(text: str) -> str:
    return _DO_IT.sub(" ", unicodedata.normalize("NFC", text or ""))


# Palavras com variações frequentes no corpus, buscadas como início de palavra. Com "$" no
# fim, só a palavra inteira conta ("gol$" não encontra "golpe").
SYNONYMS = {
    "humor": ("humor", "comed", "comic", "piada", "engracad", "risada", "zoeira"),
    "comida": ("comida", "culinari", "receita", "lanche", "gastronom", "restaurante", "prato"),
    "musica": ("musica", "cancao", "cantor", "cantora"),
    "danca": ("danca", "dancando", "coreograf"),
    "politica": ("politic", "eleic", "governo", "presidente", "deputad", "senador"),
    "noticia": ("noticia", "jornal", "reportagem"),
    "beleza": ("beleza", "maquiag", "skincare", "make"),
    "futebol": ("futebol", "gol$", "gols$", "golaco", "jogador", "campeonato"),
    "novela": ("novela",),
    "ia": ("inteligencia artificial", "feito com ia", "gerado por ia", "ferramenta de ia", " ia "),
}


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _stem(word: str) -> str:
    """Tira o plural simples, para "novelas" encontrar "novela"."""
    if len(word) > 4 and word.endswith("oes"):
        return word[:-3]
    if len(word) > 4 and word.endswith("s"):
        return word[:-1]
    return word


class Concept:
    def __init__(self, label: str, variants: Sequence[str]):
        self.label = label
        self.patterns = [self._pattern(variant) for variant in variants]

    @staticmethod
    def _pattern(variant: str):
        if variant.strip() != variant:
            return re.compile(re.escape(variant))
        if variant.endswith("$"):
            return re.compile(r"(?<![a-z0-9])" + re.escape(variant[:-1]) + r"(?![a-z0-9])")
        return re.compile(r"(?<![a-z0-9])" + re.escape(variant))

    def found(self, text: str) -> bool:
        return any(pattern.search(text) for pattern in self.patterns)


class LexicalIndex:
    def __init__(self, rows: List[Dict[str, str]], value):
        self.rows = rows
        # Nomes de músicas e áudios, para reconhecer o nome inteiro na pergunta.
        names = set()
        for row in rows:
            name = normalize(value(row, "nomeMusica")).strip()
            # "Passinho Do Jamal - Toma Toma" também é reconhecido como "passinho do jamal".
            for candidate in (name, name.split(" - ")[0].strip()):
                if len(candidate) >= 8 and candidate not in ("som original", "original sound",
                                                             "musica original", "audio original"):
                    names.add(candidate)
        self.music_names = sorted(names, key=len, reverse=True)
        self.main = [" " + normalize(" ".join(value(row, field) for field in MAIN_FIELDS)) + " "
                     for row in rows]
        self.other = [" " + normalize(" ".join(value(row, field) for field in OTHER_FIELDS)) + " "
                      for row in rows]

    def concepts(self, text: str) -> List[Concept]:
        normalized = normalize(without_request(text))
        # "além de X" e "exceto X" indicam o que a pergunta quer deixar de fora.
        normalized = re.split(r"\b(?:alem d[eoa]s?|exceto|fora d[eoa]s?|tirando)\b", normalized)[0]
        found = []
        for name in self.music_names:
            if name in normalized and not any(name in concept.label for concept in found):
                found.append(Concept(name, (name,)))
                normalized = normalized.replace(name, " ")
        if re.search(r"(?<![a-z])(?:ia|ias|inteligencia artificial)(?![a-z])", normalized):
            found.append(Concept("ia", SYNONYMS["ia"]))
            normalized = re.sub(r"inteligencia artificial", " ", normalized)
        for word in re.findall(r"#?[a-z0-9]{3,}", normalized):
            word = word.lstrip("#")
            if word in GENERIC or _stem(word) in GENERIC or word.isdigit():
                continue
            stem = _stem(word)
            variants = SYNONYMS.get(stem) or SYNONYMS.get(word) or (stem,)
            split = re.fullmatch(r"([a-z]+)(\d+)", word)
            if split:
                # "bbb26" também aparece escrito "bbb 26".
                variants = (word, f"{split.group(1)} {split.group(2)}")
            if not any(concept.label == word for concept in found):
                found.append(Concept(word, variants))
        return found

    def search(self, text: str, limit: int = 40) -> Optional[Dict]:
        """Vídeos mais pertinentes ao texto. Devolve None se nenhum termo for encontrado."""
        concepts = self.concepts(text)
        if not concepts:
            return None
        total = len(self.rows)
        presence = []
        for concept in concepts:
            main_hits = {index for index, value in enumerate(self.main) if concept.found(value)}
            other_hits = {index for index, value in enumerate(self.other)
                          if index not in main_hits and concept.found(value)}
            presence.append((concept, main_hits, other_hits))
        present = [item for item in presence if item[1] or item[2]]
        if not present:
            return None
        weights = {item[0].label: math.log(total / (1 + len(item[1]) + len(item[2]))) + 1
                   for item in present}
        # O nome de uma música, se houver, ou o termo mais raro define o recorte.
        music = [item for item in present if item[0].label in self.music_names]
        anchor = music[0] if music else min(present, key=lambda item: len(item[1]) + len(item[2]))
        candidates = anchor[1] | anchor[2]
        scores = {}
        for index in candidates:
            score = 0.0
            for concept, main_hits, other_hits in present:
                if index in main_hits:
                    score += 2 * weights[concept.label]
                elif index in other_hits:
                    score += weights[concept.label]
            scores[index] = score
        ranked = sorted(scores, key=lambda index: (-scores[index], index))
        with_all = [index for index in candidates
                    if all(index in main_hits or index in other_hits for _, main_hits, other_hits in present)]
        return {"anchor": anchor[0].label, "anchor_count": len(candidates),
                "terms": [item[0].label for item in present],
                "missing": [item[0].label for item in presence if not (item[1] or item[2])],
                "all_terms_count": len(with_all),
                "rows": [self.rows[index] for index in ranked[:limit]]}
