"""Persistência e validação da extração de pessoas por vídeo."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.video_facts import extract_names, load_names, save_names


class _Response:
    def __init__(self, data):
        self.data = data

    def read(self):
        return json.dumps({"response": json.dumps(self.data)}).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestVideoFacts(unittest.TestCase):
    def test_cache_invalida_descricao_alterada(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "facts.sqlite")
            save_names([("1", "Ana aparece no vídeo.")], {"1": ["Ana"]}, path)
            self.assertEqual(load_names([("1", "Ana aparece no vídeo.")], path), {"1": ["Ana"]})
            self.assertEqual(load_names([("1", "Outra descrição.")], path), {})

    @patch("src.video_facts.urllib.request.urlopen")
    def test_extracao_descarta_nome_ausente_da_descricao(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"videos": [
            {"id": "1", "names": ["Ana Paula", "Pessoa inventada"]},
            {"id": "2", "names": []},
        ]})
        result = extract_names([("1", "Ana Paula aparece na tela."),
                                ("2", "Uma pessoa não identificada aparece.")])
        self.assertEqual(result, {"1": ["Ana Paula"], "2": []})

    @patch("src.video_facts.urllib.request.urlopen")
    def test_lote_incompleto_nao_pode_ser_salvo(self, mock_urlopen):
        mock_urlopen.return_value = _Response({"videos": [{"id": "1", "names": []}]})
        with self.assertRaises(ValueError):
            extract_names([("1", "Uma pessoa aparece."), ("2", "Outra pessoa aparece.")])


if __name__ == "__main__":
    unittest.main()
