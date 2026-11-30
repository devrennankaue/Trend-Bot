"""Consultas do modo cego sobre o corpus sem métricas de desempenho."""
import csv
import hashlib
import re
from collections import defaultdict
from typing import Dict, List, Optional

from .blind_schema import forbidden_columns
from .corpus_metrics import CorpusMetrics
from .genre_rules import classify_genres


class BlindModeError(RuntimeError):
    """O arquivo indicado ao modo cego contém colunas de desempenho."""


class BlindCorpus(CorpusMetrics):
    """Mantém as contagens de conteúdo e devolve perguntas de desempenho para estimativa."""

    EXAMPLE_SELECTION = "selecionados por diversidade de conteúdo"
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

    def asks_performance(self, question: str) -> bool:
        return bool(self.PERFORMANCE_TERMS.search(self._normalize(question)))

    def answer(self, question: str) -> Optional[str]:
        self.last_estimate_request = False
        if self.asks_performance(question):
            # Sem métricas, a pergunta vira estimativa feita pela LLM a partir do conteúdo.
            self.last_match_count = None
            self.last_topic_report = None
            self.last_estimate_request = True
            return None
        return super().answer(question)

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

    def topic_examples(self, topic: str, limit: int = 6) -> List[Dict[str, str]]:
        """Vídeos de um tema, com os campos de conteúdo usados na análise pela LLM."""
        fields = ("postagem", "resumo", "descricaoVideo", "transcricaoVideo")
        with open(self.csv_path, encoding="utf-8-sig", newline="") as csv_file:
            matches = [row for row in csv.DictReader(csv_file) if any(
                topic in self._normalize(self._value(row, field)) for field in fields)]
        examples, seen = [], set()
        for row in self._order_topic_matches(matches):
            video_id = self._value(row, "IDPostagemFonte")
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            examples.append(self.content_card(row))
            if len(examples) == limit:
                break
        return examples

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
            "legenda": " ".join(self._value(row, "postagem").split())[:300],
            "inicio_da_fala": transcription[:250],
            "resumo": self._value(row, "resumo"),
            "descricao": " ".join(self._value(row, "descricaoVideo").split())[:600],
            "analise_visual": self._value(row, "analiseVideo")[:400],
            "url": self._value(row, "URL"),
        }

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
            if card[key]:
                lines.append(f"{label}: {card[key]}")
        return "\n".join(lines)
