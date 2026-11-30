"""Comparação exploratória de grupos de conteúdo com a taxa de engajamento.

Este módulo lê métricas de desempenho e não pode ser usado no modo cego. As
regras de classificação ficam em `src/genre_rules.py`.
"""
import statistics
from collections import defaultdict

from .genre_rules import GENRE_RULES, _value, classify_genres  # noqa: F401

MIN_GROUP_SIZE = 40


def compare_engagement(rows):
    groups = defaultdict(list)
    valid_metrics = 0
    labeled = 0
    for row in rows:
        raw = _value(row, "taxaEngajamento_mais_recente")
        try:
            rate = float(raw.replace(",", "."))
        except ValueError:
            continue
        if rate < 0:
            continue
        valid_metrics += 1
        genres = classify_genres(row)
        if genres:
            labeled += 1
        for genre in genres:
            groups[genre].append((rate, _value(row, "IDPostagemFonte")))
    results = []
    for genre, videos in groups.items():
        if len(videos) < MIN_GROUP_SIZE:
            continue
        median = statistics.median(rate for rate, _ in videos)
        examples = [video_id for _, video_id in sorted(videos, key=lambda item: abs(item[0] - median))
                    if video_id][:3]
        results.append({"genre": genre, "count": len(videos), "median": median,
                        "mean": statistics.mean(rate for rate, _ in videos),
                        "examples": examples})
    results.sort(key=lambda item: (-item["median"], -item["count"], item["genre"]))
    return {"results": results, "valid_metrics": valid_metrics, "labeled": labeled,
            "total": len(rows)}
