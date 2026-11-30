"""Testes do modo cego: nenhum número de desempenho chega ao TrendBot."""
import csv
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
if os.path.join(ROOT_DIR, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT_DIR, "scripts"))

import exportar_verificacao  # noqa: E402
import gerar_corpus_cego  # noqa: E402
from src.answer_log import AnswerLog  # noqa: E402
from src.blind_corpus import BlindCorpus, BlindModeError  # noqa: E402
from src.blind_schema import (ALLOWED_COLUMNS, forbidden_columns, sanitize_outcome_text,  # noqa: E402
                              sanitize_topics)
from src.bot import TrendBot  # noqa: E402
from src.config import BLIND_ESTIMATE_NOTICE, BLIND_PROMPT_TEMPLATE  # noqa: E402
from src.ingestor import TrendDataIngestor  # noqa: E402

DESCRICAO = ("Um homem ensina uma receita de bolo de cenoura na cozinha. "
             "O apelo viral reside na receita simples e no passo a passo, gerando compartilhamentos. "
             "A relevância do vídeo é alta e favorece a viralização.")


def _original_rows():
    return [
        {"IDPostagemFonte": "101", "URL": "https://www.tiktok.com/@ana/video/101", "dataPublicacao": "2026-04-01",
         "duracaoVideo": "40", "postagem": "Bolo fácil #receita", "transcricaoVideo": "Hoje vou fazer bolo.",
         "descricaoVideo": DESCRICAO, "resumo": "Receita de bolo de cenoura. Tem potencial de viralização.",
         "analiseVideo": "{}", "assuntos_llm": "1: Receitas caseiras || 2: Conteúdo viral", "nomeMusica": "som original",
         "autorMusica": "ana", "originalMusica": "1", "IDUsuarioFK": "7", "usuario_nome": "ana",
         "usuario_apelido": "Ana", "nomeIdioma": "Português", "plays_mais_recente": "9900000",
         "curtidas_mais_recente": "500000", "taxaEngajamento_mais_recente": "12.5",
         "dataVisita_metricas_mais_recente": "2026-04-20"},
        {"IDPostagemFonte": "102", "URL": "https://www.tiktok.com/@beto/video/102", "dataPublicacao": "2026-04-02",
         "duracaoVideo": "20", "postagem": "Pudim #receita", "transcricaoVideo": "Pudim de leite.",
         "descricaoVideo": "Uma mulher prepara pudim de leite.", "resumo": "Receita de pudim de leite.",
         "analiseVideo": "{}", "assuntos_llm": "", "nomeMusica": "Música X", "autorMusica": "X",
         "originalMusica": "0", "IDUsuarioFK": "8", "usuario_nome": "beto", "usuario_apelido": "Beto",
         "nomeIdioma": "Português", "plays_mais_recente": "100000", "curtidas_mais_recente": "1000",
         "taxaEngajamento_mais_recente": "2.0", "dataVisita_metricas_mais_recente": "2026-04-20"},
    ]


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class _Response:
    def __init__(self, text):
        self.text = text

    def read(self):
        return json.dumps({"response": self.text}).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Retriever:
    def __init__(self, documents):
        self.documents = documents

    def search(self, _question):
        return self.documents


class TestFiltroDeTextos(unittest.TestCase):
    def test_remove_julgamentos_e_guarda_a_parte_descritiva(self):
        text, changes = sanitize_outcome_text(DESCRICAO)

        self.assertIn("ensina uma receita de bolo de cenoura", text)
        self.assertIn("Elementos destacados na descrição: receita simples e no passo a passo.", text)
        self.assertNotIn("viral", text.lower())
        self.assertNotIn("relevância", text.lower())
        self.assertEqual([action for action, _, _ in changes], ["aproveitada", "removida"])

    def test_sem_aproveitamento_remove_a_frase_inteira(self):
        text, _ = sanitize_outcome_text(DESCRICAO, salvage=False)

        self.assertEqual(text, "Um homem ensina uma receita de bolo de cenoura na cozinha.")

    def test_rotulos_de_assunto_avaliativos_sao_removidos(self):
        kept, removed = sanitize_topics("1: Receitas caseiras || 2: Conteúdo viral")

        self.assertEqual(kept, "1: Receitas caseiras")
        self.assertEqual(removed, ["2: Conteúdo viral"])

    def test_lista_branca_nao_tem_metricas(self):
        self.assertEqual(forbidden_columns(ALLOWED_COLUMNS), [])
        blocked = forbidden_columns(["plays_mais_recente", "curtidas_na_tabela_postagem",
                                     "taxaEngajamento_mais_recente", "dataColeta", "postagem"])
        self.assertEqual(len(blocked), 4)


class TestCorpusCego(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.source = os.path.join(self.directory.name, "original.csv")
        _write_csv(self.source, _original_rows())
        self.output = os.path.join(self.directory.name, "cego")
        self.manifest = gerar_corpus_cego.generate(self.source, self.output)
        self.blind_csv = os.path.join(self.output, gerar_corpus_cego.BLIND_CSV_NAME)

    def tearDown(self):
        self.directory.cleanup()

    def test_corpus_cego_so_tem_colunas_permitidas_e_nenhum_numero_de_desempenho(self):
        with open(self.blind_csv, encoding="utf-8", newline="") as csv_file:
            reader = csv.DictReader(csv_file)
            rows = list(reader)
        self.assertEqual(reader.fieldnames, list(ALLOWED_COLUMNS))
        content = Path(self.blind_csv).read_text(encoding="utf-8")
        for value in ("9900000", "500000", "12.5", "2026-04-20"):
            self.assertNotIn(value, content)
        self.assertTrue(rows[0]["usuario_nome"].startswith("criador_"))
        self.assertNotIn("viral", rows[0]["descricaoVideo"].lower())
        self.assertEqual(self.manifest["videos"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.output, "auditoria_filtro.csv")))

    def test_blind_corpus_recusa_o_csv_original(self):
        with self.assertRaises(BlindModeError):
            BlindCorpus(self.source)

    def test_pergunta_de_desempenho_vira_estimativa(self):
        corpus = BlindCorpus(self.blind_csv)

        self.assertIsNone(corpus.answer("Qual vídeo sobre receita tem mais visualizações?"))
        self.assertTrue(corpus.last_estimate_request)
        self.assertIsNone(corpus.answer("Qual tipo de vídeo gera mais engajamento?"))
        self.assertTrue(corpus.last_estimate_request)

    def test_contagem_de_conteudo_continua_calculada(self):
        corpus = BlindCorpus(self.blind_csv)

        answer = corpus.answer("O que estão falando sobre receita no TikTok?")

        self.assertFalse(corpus.last_estimate_request)
        self.assertIn("Encontrei 2 vídeos", answer)
        self.assertNotIn("mais vistos", answer)
        self.assertEqual(corpus.last_topic_report["selection"], BlindCorpus.EXAMPLE_SELECTION)

    def test_ingestor_cego_nao_grava_metricas_e_recusa_o_original(self):
        class _Embeddings:
            def embed_documents(self, texts):
                return [[1.0] for _ in texts]

        index_dir = os.path.join(self.directory.name, "indice")
        ingestor = TrendDataIngestor(csv_path=self.blind_csv, persist_directory=index_dir, blind=True)
        ingestor.embeddings = _Embeddings()
        ingestor.load_and_index()
        with closing(sqlite3.connect(os.path.join(index_dir, "indice_ollama.sqlite"))) as connection:
            metadata = [json.loads(row[0]) for row in connection.execute("SELECT metadata FROM documents")]
        self.assertTrue(metadata)
        self.assertTrue(all("play_count" not in item for item in metadata))

        original = TrendDataIngestor(csv_path=self.source, persist_directory=index_dir, blind=True)
        original.embeddings = _Embeddings()
        with self.assertRaises(RuntimeError):
            original.load_and_index()


class TestBotCego(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        source = os.path.join(self.directory.name, "original.csv")
        _write_csv(source, _original_rows())
        output = os.path.join(self.directory.name, "cego")
        gerar_corpus_cego.generate(source, output)
        self.corpus = BlindCorpus(os.path.join(output, gerar_corpus_cego.BLIND_CSV_NAME))
        self.documents = [{"page_content": "Resumo: Receita de bolo de cenoura.", "metadata": {"video_id": "101"}},
                          {"page_content": "Resumo: Receita de pudim de leite.", "metadata": {"video_id": "102"}}]

    def tearDown(self):
        self.directory.cleanup()

    def _prompts(self, mock_urlopen):
        return [json.loads(call.args[0].data.decode("utf-8"))["prompt"] for call in mock_urlopen.call_args_list]

    @patch("src.bot.urllib.request.urlopen")
    def test_estimativa_usa_conteudo_e_avisa_que_e_previsao(self, mock_urlopen):
        mock_urlopen.return_value = _Response(
            "**Síntese** O bolo com passo a passo provavelmente se destaca [Vídeo ID: 101]. "
            "Confiança baixa [Vídeo ID: 101].")
        bot = TrendBot(_Retriever(self.documents), metrics=self.corpus, mode="cego")

        answer = bot.ask("Qual vídeo de receita tem mais visualizações?")

        self.assertTrue(answer.startswith(BLIND_ESTIMATE_NOTICE))
        prompt = self._prompts(mock_urlopen)[0]
        self.assertIn("MODO CEGO", prompt)
        self.assertIn("estimativa", prompt)
        self.assertIn("Grupos de conteúdo: Culinária", prompt)
        for value in ("9900000", "500000", "12.5"):
            self.assertNotIn(value, prompt)

    @patch("src.bot.urllib.request.urlopen")
    def test_numeros_inventados_sao_corrigidos_ou_descartados(self, mock_urlopen):
        mock_urlopen.return_value = _Response("O vídeo teve 1,2 milhão de visualizações [Vídeo ID: 101].")
        bot = TrendBot(_Retriever(self.documents), metrics=self.corpus, mode="cego")

        answer = bot.ask("Qual vídeo de receita tem mais visualizações?")

        self.assertEqual(mock_urlopen.call_count, 2)
        self.assertIn("retire os números", self._prompts(mock_urlopen)[1])
        self.assertNotIn("1,2 milhão", answer)
        self.assertIn("Não consegui gerar uma análise", answer)

    @patch("src.bot.urllib.request.urlopen")
    def test_tema_usa_contagem_e_analise_da_llm(self, mock_urlopen):
        mock_urlopen.return_value = _Response(
            "**Síntese** Os vídeos ensinam receitas caseiras [Vídeo ID: 101] [Vídeo ID: 102].")
        bot = TrendBot(_Retriever([]), metrics=self.corpus, mode="cego")

        answer = bot.ask("O que estão falando sobre receita no TikTok?")

        self.assertIn("Encontrei 2 vídeos", answer)
        self.assertIn("Os vídeos ensinam receitas caseiras", answer)
        self.assertIn("Contagem no corpus: 2 vídeos", self._prompts(mock_urlopen)[0])

    @patch("src.bot.urllib.request.urlopen")
    def test_respostas_sao_registradas_e_exportadas_com_integridade(self, mock_urlopen):
        mock_urlopen.return_value = _Response("O bolo provavelmente se destaca [Vídeo ID: 101].")
        log_dir = os.path.join(self.directory.name, "respostas")
        log = AnswerLog(log_dir, model="llama3", session="teste")
        bot = TrendBot(_Retriever(self.documents), metrics=self.corpus, mode="cego", answer_log=log)

        bot.ask("Qual vídeo de receita tem mais visualizações?")
        log.close()
        output, rows = exportar_verificacao.export(log_dir, os.path.join(log_dir, "planilha.csv"))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tipo"], "estimativa")
        self.assertEqual(rows[0]["ids_citados"], "101")
        self.assertEqual(rows[0]["integridade"], "ok")
        with open(log.path, "a", encoding="utf-8") as log_file:
            log_file.write("\n")
        _, rows = exportar_verificacao.export(log_dir, os.path.join(log_dir, "planilha2.csv"))
        self.assertEqual(rows[0]["integridade"], "ALTERADO DEPOIS DE FECHADO")
        self.assertTrue(os.path.exists(output))

    def test_prompt_cego_proibe_numeros_e_pede_profundidade(self):
        self.assertIn("Nunca escreva números de visualizações", BLIND_PROMPT_TEMPLATE)
        self.assertIn("Leitura para quem quer criar", BLIND_PROMPT_TEMPLATE)
        self.assertIn("[Vídeo ID: 123]", BLIND_PROMPT_TEMPLATE)


if __name__ == "__main__":
    unittest.main()
