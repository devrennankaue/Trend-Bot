#!/usr/bin/env python3
"""Roda as perguntas de data/perguntas.txt pelo modo cego e resume como cada uma foi tratada.

Exemplos (PowerShell):
    python .\\scripts\\avaliar_modo_cego.py --rapido               # sem llama3: só roteamento e recorte
    python .\\scripts\\avaliar_modo_cego.py --perguntas 2,8,15      # com llama3, só essas perguntas
    python .\\scripts\\avaliar_modo_cego.py --perguntas 7 --alternativas

O modo rápido não chama o Ollama: a LLM é substituída por uma resposta fixa e a busca
semântica não é usada. Ele mostra, em segundos, para onde cada pergunta vai e quais
vídeos entrariam no contexto. Sem --rapido, cada pergunta pode levar minutos em CPU.
O resultado vai para evaluation/avaliacao_cega/ e não entra nas sessões de verificação.
"""
import argparse
import csv
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.blind_corpus import BlindCorpus  # noqa: E402
from src.bot import TrendBot  # noqa: E402
from src.config import BLIND_CSV_PATH, BLIND_INDEX_DIR  # noqa: E402


def read_questions(path: Path):
    """Lê as perguntas numeradas: a "Pronta para perguntar" e as alternativas (2b, 2c...)."""
    questions, number = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        heading = re.match(r"\s*(\d+)\.\s", line)
        if heading:
            number = heading.group(1)
            continue
        found = re.search(r"(Pronta para perguntar|Alternativas? no dataset):\s*(.+)", line)
        if not found or number is None:
            continue
        text = re.sub(r"\s*\((?:[^()]*)\)\s*$", "", found.group(2)).strip()
        if found.group(1).startswith("Pronta"):
            questions.append((number, text))
        else:
            for index, alternative in enumerate(re.split(r"\?\s+ou\s+", text)):
                alternative = alternative.strip().rstrip("?") + "?"
                questions.append((f"{number}{'bcdef'[index]}", alternative))
    return questions


class _NoSemanticSearch:
    """No modo rápido, a busca semântica (que precisa do Ollama) fica de fora."""
    k = 8

    def search(self, _question):
        return []


def _fake_generate(prompt: str, **_options) -> str:
    ids = re.findall(r"Vídeo ID: (\d+)", prompt.split("Contexto recuperado dos vídeos:")[-1])
    if not ids:
        return "Com base no corpus atual de vídeos indexados, não foram encontradas informações suficientes."
    return f"**Síntese** Resposta simulada (modo rápido) [Vídeo ID: {ids[0]}]."


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--perguntas", help="números separados por vírgula, como 2,8,15 (padrão: todas)")
    parser.add_argument("--alternativas", action="store_true", help="inclui as perguntas alternativas")
    parser.add_argument("--rapido", action="store_true", help="sem llama3 e sem busca semântica")
    parser.add_argument("--arquivo", default=str(ROOT / "data" / "perguntas.txt"))
    args = parser.parse_args()

    questions = read_questions(Path(args.arquivo))
    if not args.alternativas:
        questions = [item for item in questions if item[0].isdigit()]
    if args.perguntas:
        wanted = {value.strip() for value in args.perguntas.split(",")}
        questions = [item for item in questions if item[0] in wanted or item[0].rstrip("bcdef") in wanted]
    if not questions:
        sys.exit("Nenhuma pergunta selecionada.")

    corpus = BlindCorpus(BLIND_CSV_PATH)
    if args.rapido:
        bot = TrendBot(_NoSemanticSearch(), metrics=corpus, mode="cego")
        bot._generate = _fake_generate
    else:
        from src.retriever import TrendRetriever
        bot = TrendBot(TrendRetriever(BLIND_INDEX_DIR), metrics=corpus, mode="cego")

    output_dir = ROOT / "evaluation" / "avaliacao_cega"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"avaliacao_{datetime.now():%Y%m%d_%H%M%S}{'_rapida' if args.rapido else ''}.csv"
    fields = ["n", "pergunta", "rota", "recorte", "ids_no_contexto", "alternativa_usada", "segundos",
              "chamadas_llm", "resposta"]
    weak = []
    with open(output, "w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        for number, question in questions:
            bot.chat_history.clear()
            started = time.perf_counter()
            try:
                answer = bot.ask(question)
            except Exception as error:  # registra e segue para a próxima pergunta
                answer = f"ERRO: {error}"
            seconds = round(time.perf_counter() - started, 1)
            diagnostics = dict(bot._diagnostics)
            route = diagnostics.get("route", "")
            fallback = diagnostics.get("fallback_reason", "")
            cited = list(dict.fromkeys(re.findall(r"\[Vídeo ID:\s*([^\]]+)\]", answer)))
            writer.writerow({"n": number, "pergunta": question, "rota": route,
                             "recorte": diagnostics.get("scope", ""), "ids_no_contexto": " ".join(cited[:8]),
                             "alternativa_usada": fallback, "segundos": seconds,
                             "chamadas_llm": diagnostics.get("ollama_calls", 0),
                             "resposta": answer[:2000]})
            csv_file.flush()
            mark = "!" if (fallback or answer.startswith("ERRO") or not cited) else " "
            if mark == "!":
                weak.append(number)
            print(f"{mark} {number:>3} {route:<18} {seconds:>6}s  {question}")
            if diagnostics.get("scope"):
                print(f"        {diagnostics['scope']}")
            if fallback:
                print(f"        alternativa: {fallback}")
    print(f"\n{len(questions)} perguntas; {len(weak)} com alternativa, erro ou sem fontes: "
          f"{', '.join(weak) or 'nenhuma'}.")
    print(f"Detalhes em {output}")


if __name__ == "__main__":
    main()
