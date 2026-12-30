"""Testes do teste cego: ranking, duelos, nota e, principalmente, a trava contra vazamento."""
import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
for folder in (ROOT, ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import teste_cego_nota as nota  # noqa: E402
import teste_cego_responder as responder  # noqa: E402
import ver_gabarito  # noqa: E402
from src import blind_ranking as ranking  # noqa: E402
from src.answer_log import AnswerLog  # noqa: E402
from src.blind_corpus import BlindCorpus, BlindModeError  # noqa: E402
from src.blind_schema import ALLOWED_COLUMNS  # noqa: E402
from src.bot import TrendBot  # noqa: E402
from src.leak_guard import LeakError, LeakGuard  # noqa: E402
from src.lexical_scope import LexicalIndex  # noqa: E402


def blind_row(number, **fields):
    row = dict.fromkeys(ALLOWED_COLUMNS, "")
    row.update(IDPostagemFonte=str(7600000000000000000 + number), IDUsuarioFK=f"criador_{number}",
               URL=f"https://www.tiktok.com/@perfil{number}/video/{7600000000000000000 + number}",
               resumo=f"Receita de comida número {number}.", postagem="Comida boa #receita",
               duracaoVideo="30", nomeMusica="som original - Fulano", originalMusica="1")
    row.update(fields)
    return row


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class RankingTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "cego.csv"
        write_csv(self.path, [blind_row(number) for number in range(20)])
        self.corpus = BlindCorpus(str(self.path))
        self.bot = TrendBot(responder._NoSemanticSearch(), metrics=self.corpus, mode="cego")

    def test_reconhece_pedidos_de_lista(self):
        request = ranking.parse_request("Quais são os 5 vídeos de comida mais vistos?")
        self.assertEqual((request["top"], request["metric"]), (5, "visualizações"))
        self.assertEqual(ranking.parse_request("ranking dos vídeos de novela mais curtidos")["metric"], "curtidas")
        for question in ("Que tipo de vídeo tem mais visualizações?", "Quais criadores têm os vídeos mais vistos?",
                         "O que os vídeos mais vistos têm em comum?", "Quantos vídeos falam de BBB?"):
            self.assertIsNone(ranking.parse_request(question), question)

    def test_bot_devolve_lista_na_ordem_das_notas(self):
        prompts = []

        def generate(prompt, schema=None, **_options):
            prompts.append(prompt)
            return json.dumps({"primeiro": 3, "segundo": 1, "terceiro": 3, "quarto": 2})
        self.bot._generate = generate
        answer = self.bot.ask("Quais são os 5 vídeos de comida mais vistos?")
        result = self.bot.last_ranking
        self.assertEqual(len(result["escolhidos"]), 5)
        scores = [result["notas"][video_id] for video_id in result["escolhidos"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertIn(f"1. [Vídeo ID: {result['escolhidos'][0]}]", answer)
        self.assertEqual(len(prompts), 3)
        for prompt in prompts:
            responder.check_prompt(prompt)
            self.assertNotIn("Fulano", prompt)
            self.assertNotIn("criador_", prompt)

    def test_pedido_nao_vira_assunto(self):
        # "faça" perdia o cedilha e virava "faca": o bot achava 2 vídeos de facas em jogos.
        for question in ("faça um ranking de top 10 vídeos mais vistos sobre comida",
                         "faca um ranking dos 10 videos mais vistos sobre comida",
                         "me dê os 10 vídeos de comida mais vistos", "liste os 10 vídeos mais vistos de comida",
                         "crie um ranking dos vídeos de comida mais vistos, do maior para o menor",
                         "sobre comida, quais são os 10 vídeos mais vistos?",
                         "você consegue me mostrar os dez vídeos mais vistos de comida, por favor?"):
            request = ranking.parse_request(question)
            self.assertEqual((request["topic"], request["top"]), ("comida", 10), question)
            self.assertEqual(len(self.corpus.theme_rows(request["topic"])["rows"]), 20)
        self.assertEqual(ranking.parse_request("vídeos de faca mais vistos")["topic"], "faca")
        self.assertEqual(ranking.parse_request("qual o vídeo de novela mais visto?")["top"], 1)
        self.assertEqual(ranking.parse_request("vídeos do bbb 26 mais vistos")["top"], 10)

    def test_ranking_do_chat_vai_para_o_registro_e_recebe_nota(self):
        log = AnswerLog(self.folder.name, model="teste", session="x")
        self.bot.answer_log = log
        self.bot._generate = lambda prompt, **_options: '{"primeiro": 1, "segundo": 2, "terceiro": 3, "quarto": 4}'
        self.bot.ask("Quais os 5 vídeos de comida mais vistos?")
        entry = ver_gabarito.chat_questions(self.folder.name)[0]
        videos = {video_id: {"views": float(video_id[-3:])} for video_id in entry["ranking"]["ids_tema"]}
        result = ver_gabarito.grade(entry["ranking"], videos)
        self.assertEqual((result["n"], len(result["tema"]["ordem"]), result["lidos"]["acaso"]), (5, 20, 1.25))

    def test_notas_malformadas(self):
        self.assertEqual(ranking.parse_picks('{"primeiro": 2, "segundo": 2, "terceiro": 9}', 3, 3), [1])
        self.assertEqual(ranking.parse_picks("não sei", 3, 3), [])
        self.assertIsNone(ranking.parse_duel("não sei"))
        self.assertEqual(ranking.parse_duel('{"escolha": "B"}'), "B")

    def test_cartao_esconde_audiencia_link_e_perfil(self):
        row = blind_row(1, postagem="Bateu 2 milhões de views! 10k likes @fulano #viral https://x.com/a",
                        resumo="Vídeo viralizou com 1,5 mi de visualizações e 300 mil seguidores.")
        card = ranking.card_text(row, self.corpus._value)
        self.assertEqual(ranking.audience_clues(card), [])
        for clue in ("milh", "10k", "fulano", "viral", "1,5", "300", "x.com"):
            self.assertNotIn(clue, card.lower())

    def test_conferencia_recusa_texto_com_pista(self):
        for prompt in ("tem 2 milhões de views", "ID 7600000000000000001", "https://tiktok.com/a", "@fulano"):
            with self.assertRaises(LeakError):
                responder.check_prompt(prompt)

    def test_gol_nao_encontra_golpe(self):
        index = LexicalIndex([], lambda row, field: "")
        concept = index.concepts("futebol")[0]
        self.assertTrue(concept.found(" que gol! "))
        self.assertFalse(concept.found(" caiu no golpe do pix "))


class LeakGuardTest(unittest.TestCase):
    def setUp(self):
        self.guard = LeakGuard(ROOT, [ROOT / "data" / "cego" / "corpus_cego_5000.csv"])

    def test_recusa_fontes_com_metricas_e_rede(self):
        for path in ("data/corpus_pesquisa_5000.csv", "data/raw/postagens_tiktok.csv",
                     "docs/videos_por_visualizacoes.xlsx", "data/chroma_ollama_db/indice_ollama.sqlite",
                     "evaluation/teste_cego/relatorio_x.md"):
            with self.assertRaises(LeakError, msg=path):
                self.guard.hook("open", (str(ROOT / path), "r", 0))
        with self.assertRaises(LeakError):
            self.guard.hook("socket.connect", (None, ("www.tiktok.com", 443)))
        self.guard.hook("socket.connect", (None, ("127.0.0.1", 11434)))
        self.guard.hook("open", (str(ROOT / "data" / "cego" / "corpus_cego_5000.csv"), "r", 0))
        self.assertEqual(len(self.guard.violations), 6)

    def test_trava_instalada_bloqueia_open_e_sqlite(self):
        # Em outro processo, porque a trava não pode ser desligada depois.
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "original.csv"
            secret.write_text("plays\n1\n", encoding="utf-8")
            code = ("import sys, sqlite3; sys.path.insert(0, sys.argv[1])\n"
                    "from src.leak_guard import LeakError, LeakGuard\n"
                    "LeakGuard(sys.argv[2], []).install()\n"
                    "for attempt in (lambda: open(sys.argv[3]), lambda: sqlite3.connect(sys.argv[2] + '/x.sqlite')):\n"
                    "    try:\n        attempt()\n    except LeakError:\n        print('bloqueado')\n")
            result = subprocess.run([sys.executable, "-c", code, str(ROOT), folder, str(secret)],
                                    capture_output=True, text=True)
        self.assertEqual(result.stdout.split(), ["bloqueado", "bloqueado"], result.stderr)


class GradingTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        rows = [blind_row(number) for number in range(60)]
        write_csv(self.dir / "cego.csv", rows)
        digest = hashlib.sha256((self.dir / "cego.csv").read_bytes()).hexdigest()
        (self.dir / "manifesto.json").write_text(json.dumps({"sha256_corpus_cego": digest}), encoding="utf-8")
        original = [{**row, "plays_mais_recente": str(1000 * (number + 1))} for number, row in enumerate(rows)]
        write_csv(self.dir / "original.csv", original)
        self.videos = ver_gabarito.load_original(self.dir / "original.csv")
        self.args = SimpleNamespace(temas="comida", duelos=10, lidos=40, semente=1, simular=True)

    def answer(self):
        return responder.run(self.args, self.dir, str(self.dir / "cego.csv"), self.dir / "manifesto.json",
                             install_guard=False)

    def test_corpus_original_e_recusado(self):
        with self.assertRaises(BlindModeError):
            BlindCorpus(str(self.dir / "original.csv"))

    def test_fluxo_completo_e_lacre(self):
        path = self.answer()
        start, rankings, duels, end = nota.read_answers(path)
        self.assertEqual((len(rankings), len(duels)), (1, 10))
        self.assertNotIn("plays", path.read_text(encoding="utf-8"))
        ids = [video_id for duel in duels for video_id in duel["ids"]]
        self.assertEqual(len(ids), len(set(ids)))
        report = nota.build_report(start, rankings, duels, end, self.videos)
        self.assertIn("SIMULAÇÃO", report)
        with open(path, "a", encoding="utf-8") as log:
            log.write("\n")
        with self.assertRaises(ValueError):
            nota.read_answers(path)

    def test_corpus_cego_alterado_interrompe(self):
        with open(self.dir / "cego.csv", "a", encoding="utf-8") as target:
            target.write("\n")
        with self.assertRaises(LeakError):
            self.answer()

    def test_nota_do_ranking(self):
        ids = ver_gabarito.real_ranking(list(self.videos), self.videos)
        read = ids[:20]
        entry = {"tema_pedido": "comida", "top": 10, "ids_tema": ids, "segundos": 1,
                 "notas": {video_id: 1 for video_id in read}, "escolhidos": read[5:15]}
        grade = nota.grade_ranking(entry, self.videos)
        self.assertEqual((grade["acertos"], grade["acaso"], grade["acertos_tema"]), (5, 5.0, 5))
        perfect = nota.grade_ranking({**entry, "escolhidos": read[:10]}, self.videos)
        self.assertEqual(perfect["acertos"], 10)
        self.assertLess(nota.luck_of_rankings([perfect]), 0.01)

    def test_nota_dos_duelos_nao_premia_vicio_de_posicao(self):
        ids = ver_gabarito.real_ranking(list(self.videos), self.videos)
        best, worst = ids[0], ids[-1]
        always_a = {"tema": "comida", "ids": [worst, best], "escolhas": [worst, best]}
        right = {"tema": "comida", "ids": [worst, best], "escolhas": [best, best]}
        silent = {"tema": "comida", "ids": [worst, best], "escolhas": [None, None]}
        self.assertEqual([item["pontos"] for item in nota.grade_duels([always_a, right, silent], self.videos)],
                         [0.5, 1.0, 0.5])


if __name__ == "__main__":
    unittest.main()
