"""Exporta as respostas do modo cego para uma planilha de verificação manual.

Uso (na raiz do projeto):
    python scripts/exportar_verificacao.py
    python scripts/exportar_verificacao.py --saida evaluation/respostas_cegas/verificacao.csv

O script não lê nenhuma métrica. A planilha traz colunas vazias para quem
conferir as respostas no CSV original preencher.
"""
import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.answer_log import file_sha256  # noqa: E402
from src.config import BLIND_ANSWER_LOG_DIR  # noqa: E402

COLUMNS = ["sessao", "n", "horario", "tipo", "rota", "pergunta", "resposta", "ids_citados",
           "commit", "sha256_corpus_cego", "integridade",
           "valor_real_conferido", "acertou (sim/parcial/nao)", "observacoes"]


def load_manifest(directory: Path):
    manifest = directory / "manifesto.csv"
    if not manifest.exists():
        return {}
    with open(manifest, encoding="utf-8", newline="") as manifest_file:
        return {row["arquivo"]: row["sha256"] for row in csv.DictReader(manifest_file)}


def export(directory=BLIND_ANSWER_LOG_DIR, output=None):
    directory = Path(directory)
    output = Path(output) if output else directory / f"verificacao_{datetime.now():%Y%m%d_%H%M%S}.csv"
    hashes = load_manifest(directory)
    rows = []
    for path in sorted(directory.glob("sessao_*.jsonl")):
        expected = hashes.get(path.name)
        if expected is None:
            integrity = "sessão não fechada"
        elif expected == file_sha256(path):
            integrity = "ok"
        else:
            integrity = "ALTERADO DEPOIS DE FECHADO"
        with open(path, encoding="utf-8") as log_file:
            for line in log_file:
                if not line.strip():
                    continue
                entry = json.loads(line)
                rows.append({**{column: entry.get(column, "") for column in COLUMNS},
                             "ids_citados": ";".join(entry.get("ids_citados", [])),
                             "integridade": integrity})
    with open(output, "w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return output, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pasta", default=str(BLIND_ANSWER_LOG_DIR))
    parser.add_argument("--saida")
    args = parser.parse_args()
    output, rows = export(args.pasta, args.saida)
    altered = sum(row["integridade"] == "ALTERADO DEPOIS DE FECHADO" for row in rows)
    print(f"{len(rows)} respostas exportadas para {output}.")
    if altered:
        print(f"Atenção: {altered} respostas vêm de sessões alteradas depois de fechadas.")


if __name__ == "__main__":
    main()
