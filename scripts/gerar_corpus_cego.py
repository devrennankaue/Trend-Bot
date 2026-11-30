"""Gera o corpus do modo cego a partir do corpus de pesquisa selecionado.

Uso (na raiz do projeto):
    python scripts/gerar_corpus_cego.py
    python scripts/gerar_corpus_cego.py --manter-nomes --sem-aproveitamento

Saídas em data/cego/:
- corpus_cego_5000.csv: só colunas da lista branca, com textos gerados filtrados;
- auditoria_filtro.csv: cada frase removida, aproveitada ou sinalizada, com o motivo;
- manifesto.json: hashes, versão do filtro e contagens.
"""
import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.blind_schema import (ALLOWED_COLUMNS, CREATOR_COLUMNS, CREATOR_TEXT_COLUMNS,  # noqa: E402
                              FILTER_VERSION, GENERATED_TEXT_COLUMNS, clean_value, creator_flags,
                              forbidden_columns, pseudonym, sanitize_outcome_text, sanitize_topics)

DEFAULT_SOURCE = ROOT / "data" / "corpus_pesquisa_5000.csv"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "cego"
BLIND_CSV_NAME = "corpus_cego_5000.csv"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_blind_row(row, keep_names=False, salvage=True):
    """Retorna a linha cega e as entradas de auditoria (campo, ação, frase, resultado)."""
    video_id = clean_value(row.get("IDPostagemFonte"))
    blind = {column: clean_value(row.get(column)) for column in ALLOWED_COLUMNS}
    audit = []
    for column in GENERATED_TEXT_COLUMNS:
        text, changes = sanitize_outcome_text(blind[column], salvage=salvage)
        blind[column] = text
        audit.extend((video_id, column, action, original, result) for action, original, result in changes)
    topics, removed = sanitize_topics(blind["assuntos_llm"])
    blind["assuntos_llm"] = topics
    audit.extend((video_id, "assuntos_llm", "removida", label, "") for label in removed)
    for column in CREATOR_TEXT_COLUMNS:
        audit.extend((video_id, column, "sinalizada", sentence, "")
                     for sentence in creator_flags(blind[column]))
    if not keep_names:
        alias = pseudonym(blind["IDUsuarioFK"], blind["usuario_nome"])
        for column in CREATOR_COLUMNS:
            blind[column] = alias
    return blind, audit


def generate(source=DEFAULT_SOURCE, output_dir=DEFAULT_OUTPUT_DIR, keep_names=False, salvage=True):
    source, output_dir = Path(source), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    blind_path = output_dir / BLIND_CSV_NAME
    audit_path = output_dir / "auditoria_filtro.csv"
    counts = Counter()
    total = 0
    with open(source, encoding="utf-8-sig", newline="") as source_file, \
            open(blind_path, "w", encoding="utf-8", newline="") as blind_file, \
            open(audit_path, "w", encoding="utf-8-sig", newline="") as audit_file:
        reader = csv.DictReader(source_file)
        writer = csv.DictWriter(blind_file, fieldnames=list(ALLOWED_COLUMNS))
        writer.writeheader()
        audit_writer = csv.writer(audit_file)
        audit_writer.writerow(["IDPostagemFonte", "campo", "acao", "frase_original", "resultado"])
        for row in reader:
            blind, audit = build_blind_row(row, keep_names=keep_names, salvage=salvage)
            writer.writerow(blind)
            audit_writer.writerows(audit)
            counts.update(f"{field}:{action}" for _, field, action, _, _ in audit)
            total += 1
    if forbidden_columns(ALLOWED_COLUMNS):
        raise RuntimeError("A lista branca contém uma coluna de métrica.")
    manifest = {
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "versao_filtro": FILTER_VERSION,
        "origem": source.name,
        "sha256_origem": file_sha256(source),
        "sha256_corpus_cego": file_sha256(blind_path),
        "videos": total,
        "colunas": list(ALLOWED_COLUMNS),
        "criadores": "nomes reais" if keep_names else "pseudônimos",
        "aproveitamento_de_frases": salvage,
        "auditoria": dict(sorted(counts.items())),
    }
    (output_dir / "manifesto.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--origem", default=str(DEFAULT_SOURCE))
    parser.add_argument("--saida", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--manter-nomes", action="store_true",
                        help="Mantém nomes reais dos criadores em vez de pseudônimos.")
    parser.add_argument("--sem-aproveitamento", action="store_true",
                        help="Remove frases avaliativas inteiras, sem guardar a parte descritiva.")
    args = parser.parse_args()
    manifest = generate(args.origem, args.saida, keep_names=args.manter_nomes,
                        salvage=not args.sem_aproveitamento)
    print(f"Corpus cego com {manifest['videos']} vídeos em {Path(args.saida) / BLIND_CSV_NAME}.")
    for key, value in manifest["auditoria"].items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
