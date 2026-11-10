"""Prepara, em lotes retomáveis, os nomes citados nas descrições visuais."""
import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.corpus_metrics import CorpusMetrics
from src.video_facts import extract_names, load_names, save_names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--tema", help="Extrair somente vídeos que mencionem este tema")
    scope.add_argument("--todos", action="store_true", help="Extrair os 5.000 vídeos do corpus")
    parser.add_argument("--limite-lotes", type=int, default=None,
                        help="Parar após esta quantidade de lotes; útil para validar antes de continuar")
    parser.add_argument("--tamanho-lote", type=int, default=2,
                        help="Descrições enviadas por chamada ao Ollama (padrão: 2)")
    args = parser.parse_args()
    if args.tamanho_lote < 1 or args.limite_lotes is not None and args.limite_lotes < 0:
        parser.error("tamanho-lote deve ser positivo e limite-lotes não pode ser negativo")
    metrics = CorpusMetrics(str(ROOT / "data" / "corpus_pesquisa_5000.csv"))
    topic = metrics._normalize(args.tema) if args.tema else None
    fields = ("postagem", "resumo", "descricaoVideo", "transcricaoVideo")
    described = {}
    with open(metrics.csv_path, encoding="utf-8-sig", newline="") as csv_file:
        for row in csv.DictReader(csv_file):
            video_id = metrics._value(row, "IDPostagemFonte")
            description = metrics._value(row, "descricaoVideo")
            if not video_id or not description:
                continue
            if topic and not any(topic in metrics._normalize(metrics._value(row, field))
                                 for field in fields):
                continue
            described[video_id] = description

    saved = load_names(described.items())
    pending = [(video_id, description) for video_id, description in described.items()
               if video_id not in saved]
    print(f"Descrições no escopo: {len(described)}. Pendentes: {len(pending)}.", flush=True)
    started = time.perf_counter()
    for batch_number, start in enumerate(range(0, len(pending), args.tamanho_lote), 1):
        if args.limite_lotes is not None and batch_number > args.limite_lotes:
            break
        batch = pending[start:start + args.tamanho_lote]
        batch_started = time.perf_counter()
        names = extract_names(batch)
        save_names(batch, names)
        print(f"Lote {batch_number}: {min(start + len(batch), len(pending))}/{len(pending)} "
              f"pendentes processados em {time.perf_counter() - batch_started:.1f}s.", flush=True)
    print(f"Tempo desta execução: {time.perf_counter() - started:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
