"""Consultas do modo cego sobre o corpus sem métricas de desempenho."""
import csv
import hashlib
import json
import re
from collections import defaultdict
from typing import Dict, List, Optional

from .blind_ranking import draw_key, parse_request
from .blind_schema import forbidden_columns
from .corpus_metrics import CorpusMetrics
from .genre_rules import classify_genres
from .lexical_scope import LexicalIndex


class BlindModeError(RuntimeError):
    """O arquivo indicado ao modo cego contém colunas de desempenho."""


class BlindCorpus(CorpusMetrics):
    """Mantém as contagens de conteúdo e devolve perguntas de desempenho para estimativa."""

    EXAMPLE_SELECTION = "selecionados por diversidade de conteúdo"
    SCOPE_SELECTION = "escolhidos pelos termos da pergunta, sem repetir criador"
    PERFORMANCE_TERMS = re.compile(
        r"\b(visualizac\w*|vist[oa]s?|views|plays|engaj\w*|curtid\w*|likes?|"
        r"compartilhad\w*|compartilhament\w*|comentad\w*|salvament\w*|viraliz\w*|virais|viral|"
        r"sucesso|popularidade|alcance|repercussao|perform\w*|rende\w*|bomb\w*|"
        r"audiencia|interac\w*|envolviment\w*|resultados?|funcion\w* melhor|da mais certo)\b"
    )

    def __init__(self, csv_path: str):
        super().__init__(csv_path)
        with open(csv_path, encoding="utf-8-sig", newline="") as csv_file:
            header = next(csv.reader(csv_file), [])
        blocked = forbidden_columns(header)
        if blocked:
            raise BlindModeError(
                "O modo cego só aceita o corpus gerado por scripts/gerar_corpus_cego.py. "
                f"Colunas não permitidas em '{csv_path}': {', '.join(blocked[:8])}."
            )
        self.last_estimate_request = False
        self._all_rows = None
        self._lexical_index = None

    def asks_performance(self, question: str) -> bool:
        return bool(self.PERFORMANCE_TERMS.search(self._normalize(question)) or parse_request(question))

    MUSIC_REQUEST = re.compile(r"\b(?:musicas?|audios?|sons?|cancoes|cancao|trilhas?)\b")
    # Alguém dançando na descrição visual do vídeo.
    DANCE_ACTION = re.compile(r"\b(?:danc(?:a|am|ando|ar|ou|em|ei)|coreograf\w*|passinho\w*|"
                              r"rebol\w*|requebr\w*)\b")
    # Hashtags de dança na legenda.
    DANCE_TAG = re.compile(r"#(?:danc\w*|dance\w*|coreograf\w*|passinho\w*|choreo\w*|"
                           r"trenddedanc\w*|dancinha\w*)")

    @staticmethod
    def _has_people(row) -> bool:
        try:
            data = json.loads(row.get("analiseVideo") or "{}")
        except ValueError:
            return True
        if not isinstance(data, dict):
            return True
        return bool(data.get("presenca_pessoas")) or bool(data.get("quantidade_pessoas"))

    def dance_rows(self) -> List[Dict[str, str]]:
        """Vídeos com pessoas dançando: há pessoas no vídeo (análise visual) e a descrição
        visual mostra alguém dançando ou a legenda tem hashtag de dança. Citar "dança" só no
        texto (um look country, uma notícia) não basta."""
        chosen = []
        for row in self._rows():
            if not self._has_people(row):
                continue
            visual = self.DANCE_ACTION.search(self._normalize(self._value(row, "descricaoVideo")))
            tag = self.DANCE_TAG.search(self._normalize(self._value(row, "postagem")))
            if visual or tag:
                chosen.append(row)
        return chosen

    def music_answer(self, question: str, top: int = 8) -> Optional[str]:
        """Músicas mais usadas nos vídeos do assunto da pergunta ("que músicas usar num vídeo
        de dança?"), contadas no corpus. Sem assunto, conta no corpus inteiro."""
        normalized = self._normalize(question)
        if not self.MUSIC_REQUEST.search(normalized):
            return None
        result = self.lexical_index.search(question, limit=len(self._rows()))
        if result and result["anchor"] in self.lexical_index.music_names:
            return None  # A pergunta é sobre uma música específica, não pede uma lista.
        if result and result["anchor"] == "danca":
            rows = self.dance_rows()
            scope = f"Separei {len(rows)} vídeos do corpus em que aparece gente dançando"
        elif result:
            rows = result["rows"]
            scope = f"Olhei os {len(rows)} vídeos do corpus que falam de '{result['anchor']}'"
        else:
            rows = self._rows()
            scope = f"Olhei os {len(rows)} vídeos do corpus"
        songs, examples, original = {}, {}, 0
        for row in rows:
            song = " ".join(self._value(row, "nomeMusica").split())
            if not song:
                continue
            if self._value(row, "originalMusica") == "1" or "original" in song.lower():
                original += 1
                continue
            author = " ".join(self._value(row, "autorMusica").split())
            key = self._normalize(song)
            label = f"{song} ({author})" if author and author.lower() not in song.lower() else song
            songs[key] = songs.get(key, 0) + 1
            examples.setdefault(key, (label, self._value(row, "IDPostagemFonte")))
        self.last_match_count = len(rows)
        self.last_topic_report = None
        notice = ("Só não consigo dizer qual dá mais views: no modo cego eu não vejo visualizações "
                  "nem curtidas, então a lista mostra o que mais aparece, não o que rende mais.")
        ranked = sorted(songs.items(), key=lambda item: (-item[1], item[0]))[:top]
        if not ranked:
            return (f"{scope}, e todos usam som original ({original} vídeos), sem música de catálogo "
                    f"para sugerir. {notice}")
        lines = [f"- {examples[key][0]}: {count} vídeo{'s' if count > 1 else ''} "
                 f"[Vídeo ID: {examples[key][1]}]" for key, count in ranked]
        catalog = sum(songs.values())
        share = round(100 * original / (original + catalog)) if original + catalog else 0
        tip = (f"Se for gravar, vale ouvir os exemplos das primeiras da lista para pegar o ritmo. "
               f"E {share}% desses vídeos usam som original, então um áudio próprio também é "
               "bem comum por aqui.")
        return (f"{scope}. Estas são as músicas que mais se repetem neles:\n\n" + "\n".join(lines) +
                f"\n\n{tip}\n\n{notice}")

    def answer(self, question: str) -> Optional[str]:
        self.last_estimate_request = False
        music = self.music_answer(question)
        if music is not None:
            return music
        if self.asks_performance(question):
            # Sem métricas, a pergunta vira estimativa feita pela LLM a partir do conteúdo.
            self.last_match_count = None
            self.last_topic_report = None
            self.last_estimate_request = True
            return None
        hashtags = self.hashtag_answer(question)
        if hashtags is not None:
            return hashtags
        answer = super().answer(question)
        if answer is not None and self.last_match_count == 0:
            # Sem menção literal no corpus, a busca semântica ainda pode achar vídeos do assunto.
            self.last_match_count = None
            self.last_topic_report = None
            return None
        return answer

    @staticmethod
    def _stable_key(video_id: str) -> str:
        return hashlib.sha256(video_id.encode("utf-8")).hexdigest()

    def _order_topic_matches(self, matches):
        """Alterna grupos de conteúdo e criadores para que os exemplos não sejam parecidos."""
        groups = defaultdict(list)
        for row in sorted(matches, key=lambda row: self._stable_key(self._value(row, "IDPostagemFonte"))):
            genres = classify_genres(row)
            groups[genres[0] if genres else "Outros"].append(row)
        ordered, seen_creators = [], set()
        queues = [groups[name] for name in sorted(groups)]
        deferred = []
        while any(queues):
            for queue in queues:
                if not queue:
                    continue
                row = queue.pop(0)
                creator = self._value(row, "IDUsuarioFK") or self._value(row, "usuario_nome")
                if creator and creator in seen_creators:
                    deferred.append(row)
                    continue
                seen_creators.add(creator)
                ordered.append(row)
        return ordered + deferred

    def _rows(self) -> List[Dict[str, str]]:
        if self._all_rows is None:
            with open(self.csv_path, encoding="utf-8-sig", newline="") as csv_file:
                self._all_rows = list(csv.DictReader(csv_file))
        return self._all_rows

    @property
    def lexical_index(self) -> LexicalIndex:
        if self._lexical_index is None:
            self._lexical_index = LexicalIndex(self._rows(), self._value)
        return self._lexical_index

    def _pick(self, rows, limit: int) -> List[Dict[str, str]]:
        """Pega os mais pertinentes, evitando repetir criador enquanto houver alternativa."""
        chosen, deferred, creators, seen = [], [], set(), set()
        for row in rows:
            video_id = self._value(row, "IDPostagemFonte")
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            creator = self._value(row, "IDUsuarioFK") or self._value(row, "usuario_nome")
            if creator and creator in creators:
                deferred.append(row)
                continue
            creators.add(creator)
            chosen.append(row)
            if len(chosen) == limit:
                break
        chosen.extend(deferred[:limit - len(chosen)])
        return [self.content_card(row) for row in chosen]

    COMPARISON = re.compile(
        r"\b(?:diferenca|diferencas|compar\w*|contraste)\b.*?\b(?:entre|de|dos|das)?\s*"
        r"(?:os\s+|as\s+)?(?:videos?\s+)?(?:de|sobre)?\s*(.+?)\s+(?:e|x|vs|versus|com)\s+"
        r"(?:os\s+|as\s+)?(?:videos?\s+)?(?:de|sobre)?\s*(.+?)\s*[?!.]*$")

    def lexical_scope(self, question: str, limit: int = 4, exclude=()) -> Optional[Dict]:
        """Recorte do corpus para a pergunta, feito pelos termos mais específicos dela.

        Comparações ("diferença entre X e Y") recebem exemplos dos dois lados."""
        normalized = self._normalize(question)
        comparison = self.COMPARISON.search(normalized)
        if comparison:
            sides = []
            for side in comparison.groups():
                side = re.sub(r"^(?:(?:entre|os|as|videos?|conteudos?|de|do|da|dos|das|sobre)\s+)+", "", side)
                result = self.lexical_index.search(side)
                if result:
                    sides.append((side.strip(), result))
            if len(sides) == 2:
                per_side = max(1, limit // 2)
                cards, counts = [], []
                for side, result in sides:
                    for card in self._pick(result["rows"], per_side):
                        card["lado"] = side
                        cards.append(card)
                    counts.append(f"{result['anchor_count']} vídeos para '{side}'")
                return {"cards": cards, "comparison": [side for side, _ in sides],
                        "summary": "Contagem no corpus: " + "; ".join(counts) + "."}
        result = self.lexical_index.search(question)
        if not result:
            return None
        terms = result["terms"]
        summary = f"Contagem no corpus: {result['anchor_count']} vídeos mencionam '{result['anchor']}'"
        if len(terms) > 1:
            summary += (f"; {result['all_terms_count']} deles também mencionam "
                        + ", ".join(f"'{term}'" for term in terms if term != result["anchor"]))
        summary += "."
        excluded = set(exclude)
        rows = [row for row in result["rows"] if self._value(row, "IDPostagemFonte") not in excluded]
        return {"cards": self._pick(rows, limit), "summary": summary,
                "anchor": result["anchor"], "anchor_count": result["anchor_count"],
                "terms": terms, "missing": result["missing"]}

    def hashtag_answer(self, question: str) -> Optional[str]:
        """Hashtags que aparecem nas legendas junto com a hashtag perguntada."""
        normalized = self._normalize(question)
        tag = re.search(r"#([a-z0-9_]+)", normalized)
        if not tag or not re.search(r"\b(junto|acompanh\w*|associad\w*|relacionad\w*|aparecem com|"
                                    r"usad\w* com|combin\w*)\b", normalized):
            return None
        target = "#" + tag.group(1)
        together, examples, total = {}, {}, 0
        for row in self._rows():
            tags = set(re.findall(r"#[a-z0-9_]+", self._normalize(self._value(row, "postagem"))))
            if target not in tags:
                continue
            total += 1
            for other in tags - {target}:
                together[other] = together.get(other, 0) + 1
                examples.setdefault(other, self._value(row, "IDPostagemFonte"))
        self.last_match_count = total
        if not total:
            return None
        leaders = sorted(together.items(), key=lambda item: (-item[1], item[0]))[:8]
        if not leaders:
            return f"{total} vídeos usam {target} na legenda, sem outras hashtags junto."
        lines = [f"- {other}: {count} vídeo(s), por exemplo [Vídeo ID: {examples[other]}]."
                 for other, count in leaders]
        return (f"{total} vídeos usam {target} na legenda. Hashtags que aparecem junto com mais "
                f"frequência:\n" + "\n".join(lines) +
                "\nA contagem é por vídeo e usa só as hashtags escritas na legenda.")

    def scope_profile(self, query: str, top: int = 5) -> Optional[str]:
        """Contagens sobre todos os vídeos do recorte da pergunta, sem LLM: criadores,
        grupos de conteúdo, hashtags e músicas mais frequentes."""
        result = self.lexical_index.search(query, limit=len(self._rows()))
        if not result or not result["rows"]:
            return None
        rows = result["rows"]
        anchor = result["anchor"].replace(" ", "")
        creators, groups, tags, songs = set(), {}, {}, {}
        for row in rows:
            creators.add(self._value(row, "IDUsuarioFK") or self._value(row, "usuario_nome"))
            for group in classify_genres(row):
                groups[group] = groups.get(group, 0) + 1
            for tag in set(re.findall(r"#[a-z0-9_]+", self._normalize(self._value(row, "postagem")))):
                if tag[1:] not in (anchor, "fyp", "foryou", "foryoupage", "fy", "viral", "parati", "tiktok"):
                    tags[tag] = tags.get(tag, 0) + 1
            song = " ".join(self._value(row, "nomeMusica").split())
            if song and self._value(row, "originalMusica") != "1" and "original" not in song.lower():
                songs[song] = songs.get(song, 0) + 1

        def leaders(counts, minimum=2):
            ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            return ", ".join(f"{name} ({count})" for name, count in ranked[:top] if count >= minimum)

        lines = [f"- Publicados por {len(creators - {''})} criadores diferentes."]
        for label, counts in (("Grupos de conteúdo", groups), ("Hashtags que mais aparecem junto", tags),
                              ("Músicas mais usadas", songs)):
            text = leaders(counts)
            if text:
                lines.append(f"- {label}: {text}.")
        return "\n".join(lines) + "\n(Contagem por vídeo; um vídeo pode estar em mais de um grupo.)"

    THEME_FIELDS = ("resumo", "postagem", "assuntos_llm")
    THEME_MINIMUM = 40

    def theme_rows(self, topic: str) -> Dict:
        """Todos os vídeos de um tema, para rankings. Entram os que citam o tema em pelo menos
        dois destes campos: resumo, legenda e rótulos de assunto. Uma citação só costuma ser de
        passagem (um caso policial que menciona um restaurante); ela só vale quando o tema tem
        poucos vídeos. A ordem é por quantos campos citam o tema e, no empate, por sorteio
        fixo. Sem tema, devolve o corpus inteiro sorteado."""
        def draw(row):
            return draw_key(self._value(row, "IDPostagemFonte"))

        concepts = self.lexical_index.concepts(topic)
        if not concepts:
            return {"label": "", "rows": sorted(self._rows(), key=draw)}
        matches = []
        for row in self._rows():
            texts = [" " + self._normalize(self._value(row, field)) + " " for field in self.THEME_FIELDS]
            hits = [sum(concept.found(text) for text in texts) for concept in concepts]
            if any(hits):
                matches.append((hits, draw(row), row))
        # Todas as palavras do tema precisam aparecer. Uma que não combina com as anteriores em
        # nenhum vídeo é ignorada, e o rótulo do tema mostra só as que valeram.
        used = []
        for position in range(len(concepts)):
            if any(all(hits[index] for index in used + [position]) for hits, _, _ in matches):
                used.append(position)
        if not used:
            return {"label": " ".join(concept.label for concept in concepts), "rows": []}
        concepts = [concepts[index] for index in used]
        found = [(-min(hits[index] for index in used), key, row) for hits, key, row in matches
                 if all(hits[index] for index in used)]
        found.sort(key=lambda item: item[:2])
        strong = [item for item in found if item[0] <= -2]
        if len(strong) >= self.THEME_MINIMUM:
            found = strong
        return {"label": " ".join(concept.label for concept in concepts), "rows": [item[2] for item in found]}

    def topic_examples(self, topic: str, limit: int = 6) -> List[Dict[str, str]]:
        """Vídeos de um tema, com os campos de conteúdo usados na análise pela LLM."""
        result = self.lexical_index.search(topic)
        return self._pick(result["rows"], limit) if result else []

    def content_rows(self, video_ids) -> Dict[str, dict]:
        """Linhas do corpus cego para os IDs recuperados pelo RAG."""
        wanted = set(map(str, video_ids))
        rows = {}
        if not wanted:
            return rows
        with open(self.csv_path, encoding="utf-8-sig", newline="") as csv_file:
            for row in csv.DictReader(csv_file):
                video_id = self._value(row, "IDPostagemFonte")
                if video_id in wanted:
                    rows[video_id] = row
                    if len(rows) == len(wanted):
                        break
        return rows

    def content_card(self, row) -> Dict[str, str]:
        transcription = " ".join(self._value(row, "transcricaoVideo").replace("\\n", " ").split())
        return {
            "id": self._value(row, "IDPostagemFonte"),
            "grupos": ", ".join(classify_genres(row)) or "não classificado",
            "duracao": self._value(row, "duracaoVideo"),
            "musica": self._value(row, "nomeMusica"),
            "musica_original": self._value(row, "originalMusica"),
            "legenda": " ".join(self._value(row, "postagem").split())[:150],
            "inicio_da_fala": transcription[:150],
            "resumo": self._value(row, "resumo")[:300],
            "descricao": " ".join(self._value(row, "descricaoVideo").split())[:250],
            "analise_visual": self._visual_summary(self._value(row, "analiseVideo")),
            "url": self._value(row, "URL"),
        }

    @staticmethod
    def _visual_summary(raw: str) -> str:
        """Resume o JSON de análise visual em poucas palavras, para caber no contexto."""
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            return " ".join(raw.split())[:150]
        if not isinstance(data, dict):
            return ""
        parts = []
        if data.get("camera_shot_scale"):
            parts.append(f"plano {data['camera_shot_scale']}")
        if data.get("quantidade_pessoas") not in (None, ""):
            parts.append(f"{data['quantidade_pessoas']} pessoa(s)")
        overlay = " ".join(str(data.get("texto_escrito_sobreposto_conteudo") or "").split())
        if overlay:
            parts.append(f"texto na tela: \"{overlay[:100]}\"")
        return "; ".join(parts)

    @staticmethod
    def format_card(card: Dict[str, str]) -> str:
        lines = [f"Vídeo ID: {card['id']}", f"Grupos de conteúdo: {card['grupos']}"]
        if card["duracao"]:
            lines.append(f"Duração: {card['duracao']} s")
        if card["musica"]:
            original = (" (som original)" if card["musica_original"] == "1"
                        and "original" not in card["musica"].lower() else "")
            lines.append(f"Música: {card['musica']}{original}")
        for label, key in (("Legenda", "legenda"), ("Início da fala", "inicio_da_fala"),
                           ("Resumo", "resumo"), ("Descrição visual", "descricao"),
                           ("Análise visual", "analise_visual")):
            # Com resumo, a descrição visual repete o mesmo conteúdo e só alonga o prompt.
            if card[key] and not (key == "descricao" and card["resumo"]):
                lines.append(f"{label}: {card[key]}")
        return "\n".join(lines)
