"""Testes de evidência e recusa de generalizações do TrendBot."""
import json
import io
import os
import sys
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from src.bot import TrendBot
from src.config import INSUFFICIENT_EVIDENCE_MESSAGE


class _Retriever:
    def __init__(self, documents):
        self.documents = documents

    def search(self, _question):
        return self.documents


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _document(video_id):
    return {"page_content": f"Evidência do vídeo {video_id}", "metadata": {"video_id": video_id}}


class TestBotEvidence(unittest.TestCase):
    @patch("src.bot.urllib.request.urlopen")
    def test_pergunta_de_visualizacoes_usa_calculo_sem_chamar_llm(self, mock_urlopen):
        class _Metrics:
            def answer(self, _question):
                return "Vídeo ID: 10, 58.600.000 visualizações."

        bot = TrendBot(_Retriever([]), metrics=_Metrics())
        self.assertEqual(bot.ask("Qual tipo de vídeo tem mais visualizações?"),
                         "Vídeo ID: 10, 58.600.000 visualizações.")
        mock_urlopen.assert_not_called()

    @patch("src.bot.urllib.request.urlopen")
    def test_formato_tipico_descreve_exemplos_sem_afirmar_padrao(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"response": "Há uma brincadeira visual [Vídeo ID: 1]."})
        bot = TrendBot(_Retriever([_document("1"), _document("2"), _document("1")]))

        answer = bot.ask("Qual é o formato típico de um vídeo viral de humor?")

        self.assertIn("não estabelecem um formato típico", answer)
        self.assertIn("não definiu um critério de viralidade", answer)
        self.assertIn("brincadeira visual [Vídeo ID: 1]", answer)
        prompt = json.loads(mock_urlopen.call_args.args[0].data.decode("utf-8"))["prompt"]
        self.assertIn("Descreva apenas características observáveis", prompt)

    @patch("src.bot.urllib.request.urlopen")
    def test_formato_tipico_mostra_trechos_quando_llm_recusa_sem_citar(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"response": INSUFFICIENT_EVIDENCE_MESSAGE})
        documents = [{"page_content": "Humor autodepreciativo com a surpresa de um cachorro.",
                      "metadata": {"video_id": "123"}}]
        bot = TrendBot(_Retriever(documents))

        answer = bot.ask("Qual é o formato típico de um vídeo viral de humor?")

        self.assertIn("não estabelecem um formato típico", answer)
        self.assertIn("[Vídeo ID: 123] Humor autodepreciativo", answer)
        self.assertIn("Fontes do corpus: Vídeo ID: 123.", answer)

    @patch("src.bot.urllib.request.urlopen")
    def test_formato_tipico_busca_exemplos_textuais_se_semantica_falhar(self, mock_urlopen):
        class _RetrieverComFallback(_Retriever):
            def find_examples(self, _terms):
                return [{"page_content": "Piada visual de humor com reação inesperada.",
                         "metadata": {"video_id": "456"}}]

        mock_urlopen.return_value = _Response({"response": INSUFFICIENT_EVIDENCE_MESSAGE})
        bot = TrendBot(_RetrieverComFallback([_document("1")]))

        answer = bot.ask("Qual é o formato típico de um vídeo viral de humor?")

        self.assertIn("[Vídeo ID: 456] Piada visual de humor", answer)
        self.assertIn("Fontes do corpus: Vídeo ID: 456.", answer)

    @patch("src.bot.urllib.request.urlopen")
    def test_fallback_usa_resumo_completo_do_csv(self, mock_urlopen):
        class _Metrics:
            def answer(self, _question):
                return None

            def example_summaries(self, _ids):
                return {"123": "Homem conta uma piada. O vídeo tem cortes rápidos."}

        mock_urlopen.return_value = _Response({"response": INSUFFICIENT_EVIDENCE_MESSAGE})
        documents = [{"page_content": "…humor com cortes…", "metadata": {"video_id": "123"}}]
        bot = TrendBot(_Retriever(documents), metrics=_Metrics())

        answer = bot.ask("Qual é o formato típico de um vídeo viral de humor?")

        self.assertIn("No resumo do CSV: Homem conta uma piada. O vídeo tem cortes rápidos.", answer)
        self.assertNotIn("…humor com cortes…", answer)

    @patch("src.bot.urllib.request.urlopen")
    def test_anexa_fontes_distintas_a_resposta(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"response": "Achado confirmado [Vídeo ID: 1]."})
        bot = TrendBot(_Retriever([_document("1"), _document("2"), _document("3")]))

        answer = bot.ask("Quais vídeos mencionam humor?")

        self.assertEqual(answer, "Achado confirmado [Vídeo ID: 1].\n\nFontes do corpus: Vídeo ID: 1.")
        request_payload = json.loads(mock_urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertIn("Vídeo ID: 1", request_payload["prompt"])

    @patch("src.bot.urllib.request.urlopen")
    def test_recusa_citacao_de_video_nao_recuperado(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"response": "Tem 123.456 visualizações [Vídeo ID: 999]."})
        bot = TrendBot(_Retriever([_document("1")]))

        self.assertEqual(bot.ask("O que mostra o vídeo?"), INSUFFICIENT_EVIDENCE_MESSAGE)

    @patch("src.bot.urllib.request.urlopen")
    def test_pergunta_sobre_tipo_que_gera_engajamento_nao_usa_quatro_exemplos(self, mock_urlopen):
        bot = TrendBot(_Retriever([_document(str(i)) for i in range(4)]))

        self.assertEqual(bot.ask("Qual tipo de vídeo gera mais engajamento no TikTok?"),
                         INSUFFICIENT_EVIDENCE_MESSAGE)
        mock_urlopen.assert_not_called()

    @patch("src.bot.urllib.request.urlopen")
    def test_pergunta_descritiva_sobre_tendencias_pode_usar_fontes(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"response": "Um vídeo mostra humor [Vídeo ID: 1]."})
        bot = TrendBot(_Retriever([_document("1")]))

        answer = bot.ask("Quais tendências aparecem nos vídeos recuperados?")

        self.assertIn("Um vídeo mostra humor [Vídeo ID: 1].", answer)
        self.assertIn("Fontes do corpus: Vídeo ID: 1.", answer)

    @patch("src.bot.urllib.request.urlopen")
    def test_sem_documentos_nao_aciona_llm(self, mock_urlopen):
        bot = TrendBot(_Retriever([]))

        self.assertEqual(bot.ask("O que mostra o vídeo?"), INSUFFICIENT_EVIDENCE_MESSAGE)
        mock_urlopen.assert_not_called()

    @patch.dict(os.environ, {"TRENDBOT_DIAGNOSTICO": "1"})
    def test_diagnostico_mostra_rota_e_quantidade_de_trechos(self):
        output = io.StringIO()
        with redirect_stderr(output):
            TrendBot(_Retriever([])).ask("O que mostra o vídeo?")
        diagnostics = json.loads(output.getvalue().split("[Diagnóstico] ", 1)[1])
        self.assertEqual(diagnostics["route"], "rag")
        self.assertEqual(diagnostics["retrieved_chunks"], 0)
        self.assertEqual(diagnostics["fallback_reason"], "no_documents")

    @patch.object(TrendBot, "_generate")
    def test_tema_aberto_usa_resumos_sem_chamar_llm(self, mock_generate):
        class _Metrics:
            last_match_count = 188
            last_topic_report = {"topic": "bbb26", "count": 188, "videos": [
                {"id": str(i), "summary": f"Resumo verificado {i}.",
                 "caption": f"Postagem BBB26 {i}.", "url": f"https://www.tiktok.com/@perfil/video/{i}"}
                for i in range(1, 4)
            ]}

            def answer(self, _question):
                return "Resposta antiga copiada do CSV."

        bot = TrendBot(_Retriever([]), metrics=_Metrics())
        answer = bot.ask("O que falam sobre BBB26?")
        self.assertIn("Encontrei 188 vídeos", answer)
        self.assertNotIn("Resposta antiga copiada", answer)
        for i in range(1, 4):
            self.assertIn(f"{i}. [Vídeo ID: {i}] Resumo verificado {i}.", answer)
            self.assertIn(f"https://www.tiktok.com/@perfil/video/{i}", answer)
        self.assertEqual(bot.ask("O que falam sobre BBB26?"), answer)
        mock_generate.assert_not_called()

    @patch.object(TrendBot, "_generate")
    def test_tema_aberto_preserva_id_e_link_verificados_sem_llm(self, mock_generate):
        class _Metrics:
            last_topic_report = {"topic": "tema", "count": 1, "videos": [
                {"id": "123", "summary": "Uma pessoa apresenta uma receita.",
                 "caption": "Receita caseira.", "url": "https://www.tiktok.com/@perfil/video/123"}
            ]}

            def answer(self, _question):
                return "Resposta antiga."

        answer = TrendBot(_Retriever([]), metrics=_Metrics()).ask("O que falam sobre tema?")
        self.assertIn("[Vídeo ID: 123] Uma pessoa apresenta uma receita.", answer)
        self.assertNotIn("999", answer)
        self.assertIn("https://www.tiktok.com/@perfil/video/123", answer)
        mock_generate.assert_not_called()

    @patch("src.bot.urllib.request.urlopen")
    def test_resposta_calculada_recebe_link_sem_chamar_llm(self, mock_urlopen):
        class _Metrics:
            def answer(self, _question):
                return "[Vídeo ID: 123] tem 10 visualizações."

            def video_details(self, _ids):
                return {"123": {"id": "123", "summary": "Pessoa prepara uma receita simples. Fim.",
                                "url": "https://www.tiktok.com/@perfil/video/123"}}

        answer = TrendBot(_Retriever([]), metrics=_Metrics()).ask("Qual vídeo tem mais visualizações?")
        self.assertIn("10 visualizações", answer)
        self.assertIn("[Vídeo ID: 123] Pessoa prepara uma receita simples.", answer)
        self.assertNotIn("O CSV descreve:", answer)
        self.assertIn("https://www.tiktok.com/@perfil/video/123", answer)
        mock_urlopen.assert_not_called()

    @patch("src.bot.urllib.request.urlopen")
    def test_resposta_rag_recebe_link_do_id_citado(self, mock_urlopen):
        class _Metrics:
            def answer(self, _question):
                return None

            def video_details(self, _ids):
                return {"123": {"id": "123", "url": "https://www.tiktok.com/@perfil/video/123"}}

        mock_urlopen.return_value = _Response({"response": "O vídeo mostra uma receita [Vídeo ID: 123]."})
        bot = TrendBot(_Retriever([_document("123")]), metrics=_Metrics())
        answer = bot.ask("O que o vídeo mostra?")
        self.assertIn("O vídeo mostra uma receita [Vídeo ID: 123].", answer)
        self.assertIn("https://www.tiktok.com/@perfil/video/123", answer)

    def test_link_sem_id_correspondente_nao_e_exibido(self):
        bot = TrendBot(_Retriever([]))
        video = {"id": "123", "url": "https://www.tiktok.com/@perfil/video/999"}
        self.assertEqual(bot._video_link(video), "")



if __name__ == "__main__":
    unittest.main()
