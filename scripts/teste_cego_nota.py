#!/usr/bin/env python3
"""Passo 2 do teste cego: compara as respostas gravadas com o dataset original e dá a nota.

Só este passo (e scripts/ver_gabarito.py) abre as métricas. Ele não chama o bot, e recusa
respostas incompletas ou alteradas depois do passo 1.

    python .\\scripts\\teste_cego_nota.py                      # o teste mais recente
    python .\\scripts\\teste_cego_nota.py respostas_X.jsonl     # um teste específico
"""
import argparse
import hashlib
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for folder in (ROOT, ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from ver_gabarito import OUTPUT_DIR, load_original, number, real_ranking, short_text  # noqa: E402

CLEAR_RATIO = 2


def read_answers(path: Path):
    seal = path.with_suffix(".sha256")
    if not seal.exists():
        raise ValueError(f"{path.name} está incompleto: o passo 1 não chegou ao fim. Rode-o de novo.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != seal.read_text(encoding="utf-8").strip():
        raise ValueError(f"{path.name} foi alterado depois do teste. Rode o passo 1 de novo.")
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return (entries[0], [item for item in entries if item["tipo"] == "ranking"],
            [item for item in entries if item["tipo"] == "duelo"], entries[-1])


def top_set(ranking, videos, size):
    """Os primeiros da lista real, incluindo quem empata com o último."""
    if not ranking:
        return set()
    cut = videos[ranking[min(size, len(ranking)) - 1]]["views"]
    return {video_id for video_id in ranking if videos[video_id]["views"] >= cut}


def grade_ranking(entry, videos):
    chosen, size = entry["escolhidos"], entry["top"]
    read = real_ranking(entry["notas"], videos)
    theme = real_ranking(entry["ids_tema"], videos)
    top_read, top_theme = top_set(read, videos, size), top_set(theme, videos, size)
    return {"tema": entry["tema_pedido"], "lidos": len(read), "total": len(theme), "n": len(chosen),
            "acertos": len(top_read & set(chosen)), "acaso": len(chosen) * len(top_read) / max(1, len(read)),
            "acertos_tema": len(top_theme & set(chosen)),
            "acaso_tema": len(chosen) * len(top_theme) / max(1, len(theme)),
            "alcancaveis": len(top_theme & set(read)),
            "notas_distintas": len(set(entry["notas"].values())),
            "ranking": theme, "top_read": top_read, "lidos_ids": set(read), "escolhidos": chosen,
            "segundos": entry["segundos"]}


def luck_of_rankings(grades, trials=20000):
    """Chance de um sorteio acertar, no total, tanto quanto o bot ou mais."""
    rng = random.Random(1)
    real = sum(grade["acertos"] for grade in grades)
    wins = 0
    for _ in range(trials):
        total = sum(sum(value < len(grade["top_read"]) for value in rng.sample(range(grade["lidos"]), grade["n"]))
                    for grade in grades)
        wins += total >= real
    return wins / trials


def grade_duels(duels, videos):
    results = []
    for duel in duels:
        views = [videos[video_id]["views"] for video_id in duel["ids"]]
        if None in views or views[0] == views[1]:
            continue
        winner = duel["ids"][views.index(max(views))]
        picks = duel["escolhas"]
        # Meio ponto por ordem: quem só repete "A" fica com 50%, como o acaso.
        points = sum(0.5 * (pick == winner) if pick else 0.25 for pick in picks)
        results.append({"tema": duel["tema"], "pontos": points, "firme": picks[0] == picks[1] and bool(picks[0]),
                        "razao": max(views) / max(1, min(views))})
    return results


def duel_summary(results):
    firm = [item for item in results if item["firme"]]
    hits = sum(item["pontos"] == 1 for item in firm)
    luck = sum(math.comb(len(firm), k) for k in range(hits, len(firm) + 1)) / 2 ** len(firm) if firm else 1
    return {"n": len(results), "nota": 100 * sum(item["pontos"] for item in results) / len(results) if results else 0,
            "firmes": len(firm), "certos": hits, "sorte": luck}


def decimal(value, digits=1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def verdict(luck: float) -> str:
    if luck < 0.05:
        return f"melhor que o acaso (um sorteio só iria tão bem em {decimal(100 * luck)}% das vezes)"
    return f"não dá para separar do acaso (um sorteio iria tão bem em {decimal(100 * luck, 0)}% das vezes)"


def build_report(start, rankings, duels, end, videos):
    lines = ["# Teste do dataset cego", ""]
    if start["simulado"]:
        lines += ["> **SIMULAÇÃO: respostas sorteadas, sem modelo. Estes números não medem o bot.**", ""]
    lines += [f"Modelo: {start['modelo']}. Teste feito em {start['horario'].replace('T', ' ')}.", "", "## Resultado", ""]
    grades = [grade_ranking(entry, videos) for entry in rankings]
    grades = [grade for grade in grades if grade["n"]]
    if grades:
        hits, picks = sum(g["acertos"] for g in grades), sum(g["n"] for g in grades)
        chance = sum(g["acaso"] for g in grades)
        lines += [f"- **Rankings:** acertou {hits} de {picks}; o acaso acertaria {decimal(chance)}. "
                  f"Resultado: {verdict(luck_of_rankings(grades))}."]
    results = grade_duels(duels, videos)
    summary = duel_summary(results)
    if results:
        lines += [f"- **Duelos:** {decimal(summary['nota'], 0)}% de acerto em {summary['n']} duelos; o acaso "
                  f"acerta 50%. Resultado: {verdict(summary['sorte'])}."]
    if grades:
        lines += ["", "## Rankings", "",
                  "Em cada tema, o modelo leu uma parte dos vídeos e escolheu 10. A nota principal compara a "
                  "escolha com os mais vistos **entre os que ele leu**. A coluna do tema inteiro é mais dura: "
                  "inclui vídeos que ele nem chegou a ler.", "",
                  "Um vídeo entra no tema quando o tema aparece em pelo menos dois destes textos: resumo, "
                  "legenda e rótulos de assunto. O filtro é automático e pode deixar passar algum vídeo "
                  "fora do assunto.", "",
                  "| Tema | Vídeos lidos | Acertos | Acaso | Vídeos no tema | Acertos no tema inteiro | Acaso |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        lines += [f"| {g['tema']} | {g['lidos']} | {g['acertos']} de {g['n']} | {decimal(g['acaso'])} | "
                  f"{g['total']} | {g['acertos_tema']} de {g['n']} (máximo possível: {g['alcancaveis']}) | "
                  f"{decimal(g['acaso_tema'])} |" for g in grades]
        flat = [g["tema"] for g in grades if g["notas_distintas"] <= 1]
        if flat:
            lines += ["", f"Atenção: em {', '.join(flat)} o modelo deu a mesma nota a todos os vídeos. "
                          "Ali a lista saiu do desempate por sorteio."]
        firsts = [place for entry in rankings for place in entry.get("primeiros_lugares", [])]
        if firsts:
            place, times = Counter(firsts).most_common(1)[0]
            if times > len(firsts) / 2:
                lines += ["", f"Atenção: em {times} de {len(firsts)} grupos o modelo pôs em primeiro o vídeo da "
                              f"posição {place}. Isso indica que ele escolheu pela posição, não pelo conteúdo."]
        for grade in grades:
            lines += ["", f"### {grade['tema'].capitalize()}: os 10 mais vistos de verdade", "",
                      "| Posição real | Vídeo | Views | O cego escolheu? |", "|---:|---|---:|---|"]
            for position, video_id in enumerate(grade["ranking"][:10], 1):
                state = ("Sim" if video_id in grade["escolhidos"] else
                         "Não, mas leu" if video_id in grade["lidos_ids"] else "Não chegou a ler")
                text = short_text(videos[video_id], 80).replace("|", "/")
                lines.append(f"| {position} | [{text}]({videos[video_id]['url']}) | "
                             f"{number(videos[video_id]['views'])} | {state} |")
            place = {video_id: index for index, video_id in enumerate(grade["ranking"], 1)}
            lines += ["", f"O que o cego escolheu em {grade['tema']}, na ordem dele:", "",
                      "| Ordem do cego | Vídeo | Views | Posição real no tema |", "|---:|---|---:|---:|"]
            for position, video_id in enumerate(grade["escolhidos"], 1):
                text = short_text(videos[video_id], 80).replace("|", "/")
                lines.append(f"| {position} | [{text}]({videos[video_id]['url']}) | "
                             f"{number(videos[video_id]['views'])} | {place[video_id]} de {grade['total']} |")
    if results:
        clear = duel_summary([item for item in results if item["razao"] >= CLEAR_RATIO])
        lines += ["", "## Duelos", "",
                  "Cada par foi perguntado duas vezes, trocando a ordem. Se o modelo muda de resposta com a "
                  "ordem, ele não tem opinião firme e o duelo vale meio ponto.", "",
                  "| Grupo | Duelos | Nota | Respostas firmes | Firmes certas |", "|---|---:|---:|---:|---:|",
                  f"| Todos | {summary['n']} | {decimal(summary['nota'], 0)}% | {summary['firmes']} | {summary['certos']} |",
                  f"| Um teve pelo menos {CLEAR_RATIO}x mais views | {clear['n']} | {decimal(clear['nota'], 0)}% | "
                  f"{clear['firmes']} | {clear['certos']} |"]
        for theme in dict.fromkeys(item["tema"] for item in results):
            part = duel_summary([item for item in results if item["tema"] == theme])
            lines.append(f"| Tema {theme} | {part['n']} | {decimal(part['nota'], 0)}% | {part['firmes']} | {part['certos']} |")
    lines += ["", "## Conferência de vazamento", "",
              f"- Arquivos de dados abertos pelo teste: {', '.join(end['arquivos_de_dados_abertos'])}.",
              f"- Trava de arquivos e de internet: {'ligada' if end['trava_ativa'] else 'DESLIGADA'}.",
              f"- Textos enviados ao modelo e conferidos: {end['textos_conferidos']}. Nenhum tinha número de "
              "audiência, link, perfil ou ID de vídeo.",
              "- As respostas estavam gravadas e lacradas antes de este relatório abrir as views.",
              "", "## Limitações", "",
              "- Todos os vídeos têm pelo menos 100 mil views. O teste mede quem foi melhor entre vídeos que já "
              "foram bem.",
              "- Resumos e descrições foram gerados por um modelo, e não se sabe se ele viu as métricas. As "
              "frases que julgam desempenho foram removidas, mas uma influência indireta não pode ser excluída.",
              "- Nomes famosos citados no conteúdo continuam no texto e podem ajudar o modelo, por conhecimento "
              "de fora do dataset.",
              "- O teste mede a estimativa de desempenho, não se a busca do RAG traz os vídeos certos.",
              "- Se o bot for ajustado depois de ver este relatório, repita com outra semente e outros temas "
              "(`--semente`, `--temas`), senão a nota fica otimista.", ""]
    return "\n".join(lines)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arquivo", nargs="?", help="respostas do passo 1 (padrão: o teste mais recente)")
    args = parser.parse_args()
    if args.arquivo:
        path = Path(args.arquivo)
        path = path if path.exists() else OUTPUT_DIR / path.name
    else:
        found = sorted(OUTPUT_DIR.glob("respostas_*.jsonl"))
        if not found:
            sys.exit("Nenhum teste encontrado. Rode antes: python scripts/teste_cego_responder.py")
        path = found[-1]
    try:
        answers = read_answers(path)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    report = build_report(*answers, load_original())
    output = path.with_name(path.name.replace("respostas_", "relatorio_")).with_suffix(".md")
    output.write_text(report, encoding="utf-8")
    print(report.split("\n## Rankings")[0].split("\n## Duelos")[0].strip())
    print(f"\nRelatório completo em {output}")


if __name__ == "__main__":
    main()
