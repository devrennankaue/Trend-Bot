#!/usr/bin/env python3
"""Compara o que o bot cego respondeu com a resposta certa do dataset original.

Não usa IA e não conversa com o bot. As perguntas são as que você fez no chat (main.py).

Exemplos (PowerShell):
    python .\\scripts\\ver_gabarito.py                    # mostra suas perguntas; escolha uma
    python .\\scripts\\ver_gabarito.py --placar           # soma os acertos de todas elas
    python .\\scripts\\ver_gabarito.py futebol            # só a resposta certa de um tema
    python .\\scripts\\ver_gabarito.py "Qual o vídeo de novela mais visto?"
    python .\\scripts\\ver_gabarito.py --video 7629765378280901908 7630921971563351316
    python .\\scripts\\ver_gabarito.py futebol --salvar    # grava também um CSV para o Excel

O tema usa o mesmo filtro do bot cego, então as duas listas falam dos mesmos vídeos. Os
números vêm das colunas "_mais_recente" de data/corpus_pesquisa_5000.csv.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.blind_corpus import BlindCorpus  # noqa: E402
from src.blind_ranking import draw_key, parse_request  # noqa: E402
from src.config import BLIND_ANSWER_LOG_DIR, BLIND_CSV_PATH  # noqa: E402

ORIGINAL_CSV = ROOT / "data" / "corpus_pesquisa_5000.csv"
OUTPUT_DIR = ROOT / "evaluation" / "teste_cego"
METRICS = {"views": "plays_mais_recente", "curtidas": "curtidas_mais_recente",
           "comentarios": "comentarios_mais_recente", "compartilhamentos": "compartilhamentos_mais_recente",
           "salvamentos": "salvamentos_mais_recente", "engajamento": "taxaEngajamento_mais_recente"}
QUESTION_METRICS = {"visualizações": "views", "comentários": "comentarios"}


def load_original(path=ORIGINAL_CSV):
    """Vídeos do dataset original por ID, com as métricas em número (None se faltar)."""
    videos = {}
    with open(path, encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            video = {"url": row.get("URL", ""), "resumo": row.get("resumo") or "",
                     "legenda": row.get("postagem") or "", "criador": row.get("usuario_nome", "")}
            for name, column in METRICS.items():
                try:
                    video[name] = float(row.get(column) or "")
                except ValueError:
                    video[name] = None
            videos[row["IDPostagemFonte"]] = video
    return videos


def real_ranking(ids, videos, metric="views"):
    """IDs do maior para o menor valor real."""
    known = [video_id for video_id in ids if videos.get(video_id, {}).get(metric) is not None]
    return sorted(known, key=lambda video_id: (-videos[video_id][metric], draw_key(video_id)))


def number(value) -> str:
    if value is None:
        return "sem dado"
    if value != int(value):
        return f"{value:.2f}".replace(".", ",")
    return f"{int(value):,}".replace(",", ".")


def short_text(video, size=110) -> str:
    text = " ".join((video["resumo"] if video["resumo"] != "NULL" else video["legenda"]).split())
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "…"


def show_ranking(topic, top, metric, videos, save=False):
    theme = BlindCorpus(BLIND_CSV_PATH).theme_rows(topic)
    ranking = real_ranking([row["IDPostagemFonte"] for row in theme["rows"]], videos, metric)
    about = f"sobre '{theme['label']}'" if theme["label"] else "do corpus inteiro"
    if not ranking:
        print(f"Nenhum vídeo {about} no corpus.")
        return
    print(f"\n{len(ranking)} vídeos {about}. Os {min(top, len(ranking))} com mais {metric}, no dataset original:\n")
    for position, video_id in enumerate(ranking[:top], 1):
        video = videos[video_id]
        print(f"{position:>3}. {number(video[metric]):>12} {metric}  ID {video_id}  @{video['criador']}")
        print(f"     {short_text(video)}\n     {video['url']}")
    if save:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        name = "_".join(theme["label"].split()) or "corpus"
        output = OUTPUT_DIR / f"gabarito_{name}_{metric}.csv"
        with open(output, "w", encoding="utf-8-sig", newline="") as target:
            writer = csv.writer(target, delimiter=";")
            writer.writerow(["posicao", "id", *METRICS, "criador", "resumo", "link"])
            for position, video_id in enumerate(ranking, 1):
                video = videos[video_id]
                writer.writerow([position, f"'{video_id}", *(number(video[name]) for name in METRICS),
                                 video["criador"], short_text(video, 300), video["url"]])
        print(f"\nLista completa do tema em {output}")


def chat_questions(directory=BLIND_ANSWER_LOG_DIR):
    """Perguntas feitas no chat cego, da mais recente para a mais antiga."""
    entries = []
    for path in Path(directory).glob("sessao_*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # Linha ainda sendo gravada por um chat aberto.
            if entry.get("modo") == "cego" and entry.get("rota") != "greeting":
                entries.append(entry)
    return sorted(entries, key=lambda entry: (entry["horario"], entry["n"]), reverse=True)


def full_question(entry) -> str:
    """Em continuações como "e sobre novela?", mostra também a pergunta que o bot entendeu."""
    understood = entry.get("diagnostico", {}).get("resolved_question")
    question = entry["pergunta"]
    return question if not understood or understood in question else f"{question} [{understood}]"


def grade(ranking, videos):
    """Acertos da lista do bot, no mesmo recorte: entre os vídeos lidos e no tema inteiro."""
    metric = QUESTION_METRICS.get(ranking["metrica"], ranking["metrica"])
    chosen, size = ranking["escolhidos"], ranking["top"]

    def compare(ids):
        order = real_ranking(ids, videos, metric)
        if not order:
            return {"ordem": [], "acertos": 0, "acaso": 0.0}
        cut = videos[order[min(size, len(order)) - 1]][metric]
        best = {video_id for video_id in order if videos[video_id][metric] >= cut}
        return {"ordem": order, "acertos": len(best & set(chosen)),
                "acaso": len(chosen) * len(best) / len(order)}
    return {"metrica": metric, "n": len(chosen), "lidos": compare(ranking["notas"]),
            "tema": compare(ranking["ids_tema"])}


def decimal(value) -> str:
    return f"{value:.1f}".replace(".", ",")


def show_comparison(entry, videos):
    print(f"\nPergunta: {entry['pergunta']}\nFeita em {entry['horario'].replace('T', ' ')}, modelo {entry['modelo']}.")
    ranking = entry.get("ranking")
    if not ranking or not ranking["escolhidos"]:
        show_cited(entry, videos)
        return
    result = grade(ranking, videos)
    metric, order = result["metrica"], result["tema"]["ordem"]
    chosen, read = ranking["escolhidos"], set(ranking["notas"])
    about = f"sobre '{ranking['tema']}'" if ranking["tema"] else "do corpus inteiro"
    print(f"\nRESPOSTA CERTA (dataset original, {len(order)} vídeos {about}):")
    for position, video_id in enumerate(order[:ranking["top"]], 1):
        state = ("o bot acertou" if video_id in chosen else
                 "o bot leu e não escolheu" if video_id in read else "o bot não chegou a ler")
        print(f"{position:>3}. {number(videos[video_id][metric]):>12} {metric} | {state}\n"
              f"     {short_text(videos[video_id])}\n     {videos[video_id]['url']}")
    print("\nO QUE O BOT RESPONDEU, sem ver os números:")
    place = {video_id: index for index, video_id in enumerate(order, 1)}
    for position, video_id in enumerate(chosen, 1):
        print(f"{position:>3}. {number(videos[video_id][metric]):>12} {metric} | posição real: "
              f"{place.get(video_id, '?')} de {len(order)}\n     {short_text(videos[video_id])}")
    print(f"\nNOTA\n  Entre os {len(result['lidos']['ordem'])} vídeos que o bot leu: acertou "
          f"{result['lidos']['acertos']} de {result['n']}. No chute, acertaria {decimal(result['lidos']['acaso'])}.\n"
          f"  No tema inteiro: acertou {result['tema']['acertos']} de {result['n']}. "
          f"No chute, acertaria {decimal(result['tema']['acaso'])}.")
    firsts = ranking.get("primeiros_lugares", [])
    repeated = max(map(firsts.count, firsts), default=0)
    if len(firsts) >= 3 and repeated > len(firsts) / 2:
        print(f"  Atenção: em {repeated} de {len(firsts)} grupos o modelo pôs em primeiro o vídeo da mesma posição "
              "da lista. É sinal de que ele escolheu pela posição, não pelo conteúdo.")


def show_cited(entry, videos):
    """Perguntas sem lista de vídeos: não há nota automática, só os números reais dos citados."""
    print("\nO bot não respondeu com uma lista ordenada, então não dá para calcular a nota sozinho.")
    print("\nRESPOSTA DO BOT:\n" + entry["resposta"])
    cited = real_ranking(entry.get("ids_citados", []), videos)
    if cited:
        print("\nNÚMEROS REAIS DOS VÍDEOS QUE ELE CITOU:")
        for video_id in cited:
            print(f"  ID {video_id}: " + " | ".join(f"{name} {number(videos[video_id][name])}" for name in METRICS))
    print('\nPara ter nota, pergunte por vídeos, como "quais os 10 vídeos de X mais vistos?".')


def show_scoreboard(entries, videos):
    graded = [(entry, grade(entry["ranking"], videos)) for entry in reversed(entries)
              if entry.get("ranking") and entry["ranking"]["escolhidos"]]
    if not graded:
        print('Nenhuma pergunta com lista de vídeos ainda. Pergunte no chat algo como "quais os 10 vídeos '
              'de X mais vistos?".')
        return
    print("\nAcertos entre os vídeos que o bot leu:\n")
    for entry, result in graded:
        print(f"  {result['lidos']['acertos']:>2} de {result['n']:<2} (chute: {decimal(result['lidos']['acaso'])})  "
              f"{full_question(entry)}")
    hits = sum(result["lidos"]["acertos"] for _, result in graded)
    total = sum(result["n"] for _, result in graded)
    chance = sum(result["lidos"]["acaso"] for _, result in graded)
    print(f"\nTotal: {hits} de {total} em {len(graded)} pergunta(s). No chute, acertaria {decimal(chance)}.")
    if total < 50:
        print("Com poucas perguntas, a diferença para o chute pode ser só sorte. Faça pelo menos umas 5 "
              "perguntas de 10 vídeos antes de concluir.")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tema", nargs="*", help="tema ou pergunta; vazio mostra as perguntas do chat")
    parser.add_argument("--n", type=int, help="tamanho da lista (padrão: 10)")
    parser.add_argument("--metrica", choices=list(METRICS), help="padrão: views")
    parser.add_argument("--video", nargs="+", metavar="ID", help="mostra e compara os números destes vídeos")
    parser.add_argument("--placar", action="store_true", help="soma os acertos das perguntas feitas no chat")
    parser.add_argument("--salvar", action="store_true", help="grava a lista completa do tema em CSV")
    args = parser.parse_args()
    videos = load_original()
    if args.video:
        for video_id in real_ranking(args.video, videos, args.metrica or "views"):
            video = videos[video_id]
            print(f"\nID {video_id}  @{video['criador']}\n  {short_text(video)}\n  {video['url']}")
            print("  " + " | ".join(f"{name}: {number(video[name])}" for name in METRICS))
        missing = [video_id for video_id in args.video if video_id not in videos]
        if missing:
            print("\nNão estão no corpus: " + ", ".join(missing))
        return

    def show(text):
        request = parse_request(text) or {"topic": text, "top": 10, "metric": "visualizações"}
        metric = args.metrica or QUESTION_METRICS.get(request["metric"], request["metric"])
        show_ranking(request["topic"], args.n or request["top"], metric, videos, args.salvar)

    if args.tema:
        show(" ".join(args.tema))
        return
    if args.placar:
        show_scoreboard(chat_questions(), videos)
        return
    while True:
        entries = chat_questions()[:15]
        print("\nSuas perguntas no chat cego, da mais recente para a mais antiga:" if entries
              else "\nNenhuma pergunta feita no chat cego ainda.")
        for position, entry in enumerate(entries, 1):
            entry["pergunta"] = full_question(entry)
            mark = "" if entry.get("ranking") else "  (sem nota automática)"
            print(f"  {position:>2}. {entry['pergunta'][:90]}{mark}")
        try:
            text = input("\nNúmero da pergunta, ou um tema para ver só a resposta certa (Enter sai): ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text or text.lower() in {"sair", "exit", "quit"}:
            break
        if text.isdigit() and 1 <= int(text) <= len(entries):
            show_comparison(entries[int(text) - 1], videos)
        else:
            show(text)


if __name__ == "__main__":
    main()
