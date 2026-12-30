#!/usr/bin/env python3
"""Passo 1 do teste cego: o bot cego responde rankings e duelos, e as respostas são gravadas.

Este script não abre o dataset original. Uma trava (src/leak_guard.py) interrompe o teste
se algo no processo tentar ler outro arquivo de dados ou acessar a internet, e cada texto
enviado ao modelo é conferido. A nota sai no passo 2, em outro script.

Exemplos (PowerShell):
    python .\\scripts\\teste_cego_responder.py
    python .\\scripts\\teste_cego_responder.py --temas comida,novela --duelos 10
    python .\\scripts\\teste_cego_responder.py --simular     # sem Ollama, respostas sorteadas
"""
import argparse
import hashlib
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import blind_ranking  # noqa: E402
from src.blind_corpus import BlindCorpus  # noqa: E402
from src.bot import TrendBot  # noqa: E402
from src.config import BLIND_CSV_PATH, BLIND_DATA_DIR, DEFAULT_MODEL, FALLBACK_MODELS  # noqa: E402
from src.leak_guard import LeakError, LeakGuard  # noqa: E402
from src.memory import escolher_modelo  # noqa: E402

OUTPUT_DIR = ROOT / "evaluation" / "teste_cego"
MANIFEST = BLIND_DATA_DIR / "manifesto.json"
DEFAULT_THEMES = "comida,futebol,humor,novela,política"
READ_PER_THEME = 40
ROUNDS = 2  # cada vídeo é comparado em dois grupos sorteados
QUESTION = "Quais são os 10 vídeos de {theme} mais vistos?"


class _NoSemanticSearch:
    """Rankings e duelos escolhem os vídeos pelos textos do corpus cego, sem o índice."""
    k = 8

    def search(self, _question):
        return []


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_prompt(prompt: str):
    clues = blind_ranking.audience_clues(prompt)
    if re.search(r"\b\d{15,}\b", prompt):
        clues.append("ID de vídeo")
    if clues:
        raise LeakError("Teste interrompido para evitar vazamento: o texto enviado ao modelo tem "
                        + ", ".join(map(str, clues[:3])) + ".")


def simulated_generate(rng):
    """Respostas sorteadas, para conferir o teste sem o Ollama."""
    def generate(prompt, schema=None, **_options):
        if "escolha" in (schema or {}).get("properties", {}):
            return json.dumps({"escolha": rng.choice("AB")})
        return json.dumps({key: rng.choice(choice["enum"]) for key, choice in schema["properties"].items()})
    return generate


def draw_duels(corpus, themes, total: int, seed: int):
    """Sorteia pares do mesmo tema, de criadores diferentes, sem repetir vídeo e sem olhar
    views. Pares quase empatados só são separados depois, na hora da nota."""
    rng = random.Random(seed)
    used, duels = set(), []
    for position, theme in enumerate(themes):
        wanted = total // len(themes) + (position < total % len(themes))
        rows = sorted(corpus.theme_rows(theme)["rows"], key=lambda row: row["IDPostagemFonte"])
        rng.shuffle(rows)
        pool = [row for row in rows if row["IDPostagemFonte"] not in used]
        made = 0
        while made < wanted and len(pool) >= 2:
            first = pool.pop()
            second = next((row for row in reversed(pool) if row["IDUsuarioFK"] != first["IDUsuarioFK"]), None)
            if second is None:
                break
            pool.remove(second)
            used.update((first["IDPostagemFonte"], second["IDPostagemFonte"]))
            duels.append((theme, first, second))
            made += 1
    return duels


def run(args, output_dir=OUTPUT_DIR, csv_path=BLIND_CSV_PATH, manifest_path=MANIFEST, install_guard=True):
    themes = [theme.strip() for theme in args.temas.split(",") if theme.strip()]
    output_dir = Path(output_dir) / ("simulacoes" if args.simular else "")
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}{'_simulado' if args.simular else ''}"
    output = output_dir / f"respostas_{stamp}.jsonl"
    guard = LeakGuard(ROOT, [csv_path, manifest_path, output])
    if install_guard:
        guard.install()

    corpus_hash = file_sha256(csv_path)
    expected = json.loads(Path(manifest_path).read_text(encoding="utf-8"))["sha256_corpus_cego"]
    if corpus_hash != expected:
        raise LeakError("O corpus cego mudou desde que foi gerado. Rode scripts/gerar_corpus_cego.py de novo.")
    corpus = BlindCorpus(csv_path)  # recusa colunas de métricas

    model = "simulado"
    if not args.simular:
        model, warning = escolher_modelo(DEFAULT_MODEL, FALLBACK_MODELS)
        if warning:
            print(warning)
    bot = TrendBot(_NoSemanticSearch(), metrics=corpus, mode="cego", model=model)
    bot.ranking_candidates = args.lidos
    bot.ranking_rounds = ROUNDS
    bot.request_timeout = 900
    generate = simulated_generate(random.Random()) if args.simular else bot._generate
    prompts = {"total": 0}
    calls = len(themes) * ROUNDS * -(-args.lidos // blind_ranking.BATCH_SIZE) + 2 * args.duelos
    progress = {"etapa": "", "inicio": time.perf_counter()}

    def guarded_generate(prompt, **options):
        check_prompt(prompt)
        prompts["total"] += 1
        if not args.simular:
            elapsed = time.perf_counter() - progress["inicio"]
            print(f"  [{elapsed // 60:.0f}min{elapsed % 60:02.0f}s] {progress['etapa']}: "
                  f"chamada {prompts['total']} de até {calls}...", flush=True)
        return generate(prompt, **options)

    bot._generate = guarded_generate
    if not args.simular:
        print(f"Carregando {model} (até 3 minutos)...", flush=True)
        seconds = bot.warm_up()
        if seconds < 0:
            sys.exit("O Ollama não carregou o modelo. Abra o aplicativo Ollama, confira se o modelo está em "
                     "`ollama list` e rode de novo.")
        print(f"Modelo pronto em {seconds:.0f} s. O teste começou e mostra cada chamada ao modelo.", flush=True)
        progress["inicio"] = time.perf_counter()

    started = time.perf_counter()
    with open(output, "w", encoding="utf-8") as log:
        def write(entry):
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()

        write({"tipo": "inicio", "horario": datetime.now().isoformat(timespec="seconds"), "modelo": model,
               "simulado": args.simular, "sha256_corpus_cego": corpus_hash, "semente": args.semente,
               "temas": themes, "lidos_por_tema": args.lidos})
        for number, theme in enumerate(themes, 1):
            question = QUESTION.format(theme=theme)
            progress["etapa"] = f"ranking {number}/{len(themes)}, {theme}"
            bot.chat_history.clear()
            bot._last_question, bot.last_ranking = "", None
            before = time.perf_counter()
            answer = bot.ask(question)
            seconds = round(time.perf_counter() - before, 1)
            if bot.last_ranking is None:
                print(f"Ranking {number}/{len(themes)}: nenhum vídeo sobre '{theme}', tema pulado.")
                continue
            write({"tipo": "ranking", "tema_pedido": theme, "pergunta": question, "resposta": answer,
                   "segundos": seconds, **bot.last_ranking})
            print(f"Ranking {number}/{len(themes)}: {theme}, {len(bot.last_ranking['notas'])} vídeos "
                  f"lidos em {seconds:.0f} s", flush=True)
        duels = draw_duels(corpus, themes, args.duelos, args.semente)
        for number, (theme, first, second) in enumerate(duels, 1):
            ids = first["IDPostagemFonte"], second["IDPostagemFonte"]
            progress["etapa"] = f"duelo {number}/{len(duels)}"
            # Cada par é perguntado nas duas ordens: modelos pequenos tendem a repetir "A".
            direct = {"A": ids[0], "B": ids[1]}.get(bot.blind_duel(first, second))
            swapped = {"A": ids[1], "B": ids[0]}.get(bot.blind_duel(second, first))
            write({"tipo": "duelo", "tema": theme, "ids": ids, "escolhas": [direct, swapped]})
            if number % 10 == 0 or number == len(duels):
                print(f"Duelos: {number}/{len(duels)}", flush=True)
        if guard.violations:
            raise LeakError("Teste interrompido: " + "; ".join(guard.violations))
        write({"tipo": "fim", "segundos": round(time.perf_counter() - started, 1),
               "textos_conferidos": prompts["total"], "trava_ativa": install_guard,
               "arquivos_de_dados_abertos": sorted(Path(path).name for path in guard.opened)})
    output.with_suffix(".sha256").write_text(file_sha256(output) + "\n", encoding="utf-8")
    return output


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--temas", default=DEFAULT_THEMES, help=f"separados por vírgula (padrão: {DEFAULT_THEMES})")
    parser.add_argument("--duelos", type=int, default=50, help="total de duelos (padrão: 50)")
    parser.add_argument("--lidos", type=int, default=READ_PER_THEME,
                        help=f"vídeos que o modelo lê por tema (padrão: {READ_PER_THEME})")
    parser.add_argument("--semente", type=int, default=2026, help="semente do sorteio dos duelos")
    parser.add_argument("--simular", action="store_true", help="sem Ollama: respostas sorteadas")
    args = parser.parse_args()
    try:
        output = run(args)
    except LeakError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit("\nTeste interrompido. Ele não vale nota; rode de novo para fazer um completo.")
    except OSError as error:  # inclui tempo esgotado e conexão recusada
        sys.exit(f"\nO Ollama parou de responder ({error}). Reinicie o aplicativo Ollama e rode de novo.")
    print(f"\nRespostas gravadas em {output}")
    print("Agora a nota: python scripts/teste_cego_nota.py" + (f' "{output}"' if args.simular else ""))


if __name__ == "__main__":
    main()
