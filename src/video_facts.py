"""Nomes identificados em descrições visuais, salvos por vídeo para consultas posteriores."""
import hashlib
import json
import os
import re
import sqlite3
import urllib.request
from contextlib import closing
from pathlib import Path

from .config import DEFAULT_MODEL, DEFAULT_OLLAMA_URL


DEFAULT_FACTS_PATH = Path(__file__).resolve().parent.parent / "data" / "chroma_ollama_db" / "video_facts.sqlite"


def description_hash(description):
    return hashlib.sha256(description.encode("utf-8")).hexdigest()


def load_names(described, path=DEFAULT_FACTS_PATH):
    """Retorna nomes válidos para descrições que ainda correspondem ao cache."""
    if not os.path.exists(path):
        return {}
    with closing(sqlite3.connect(path)) as connection:
        try:
            saved = connection.execute(
                "SELECT video_id, description_hash, names_json FROM video_facts"
            ).fetchall()
        except sqlite3.OperationalError:
            return {}
    wanted = dict(described)
    return {video_id: json.loads(names_json) for video_id, digest, names_json in saved
            if video_id in wanted and digest == description_hash(wanted[video_id])}


def save_names(batch, names_by_video, path=DEFAULT_FACTS_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS video_facts ("
                               "video_id TEXT PRIMARY KEY, description_hash TEXT NOT NULL, "
                               "names_json TEXT NOT NULL)")
            connection.executemany(
                "INSERT OR REPLACE INTO video_facts VALUES (?, ?, ?)",
                [(video_id, description_hash(description),
                  json.dumps(names_by_video.get(video_id, []), ensure_ascii=False))
                 for video_id, description in batch],
            )


def extract_names(batch):
    """Extrai apenas nomes literalmente presentes nas descrições fornecidas."""
    prompt = (
        "Extraia nomes de pessoas que a descrição visual afirma aparecer no vídeo. "
        "Não inclua lugares, equipes, programas, obras ou pessoas apenas mencionadas como assunto. "
        "Não infira identidades. Responda somente JSON no formato "
        '{"videos":[{"id":"...","names":["Nome exato"]}]}. '
        "Use uma lista vazia quando a descrição não identificar ninguém.\nDados:\n"
        + json.dumps([{"id": video_id, "description": description}
                      for video_id, description in batch], ensure_ascii=False)
    )
    payload = json.dumps({"model": DEFAULT_MODEL, "prompt": prompt, "stream": False,
                          "format": "json", "options": {"temperature": 0}}).encode("utf-8")
    request = urllib.request.Request(f"{DEFAULT_OLLAMA_URL}/api/generate", data=payload,
                                     headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.loads(response.read().decode("utf-8"))
    extracted = json.loads(result.get("response", "{}"))
    if not isinstance(extracted.get("videos"), list):
        raise ValueError("O Ollama não retornou uma lista de vídeos.")
    descriptions = dict(batch)
    names_by_video = {video_id: [] for video_id in descriptions}
    returned_ids = set()
    for item in extracted["videos"]:
        if not isinstance(item, dict):
            continue
        video_id = str(item.get("id", ""))
        description = descriptions.get(video_id)
        if not description or not isinstance(item.get("names"), list):
            continue
        returned_ids.add(video_id)
        for name in item["names"]:
            if (isinstance(name, str) and len(name.strip()) >= 3
                    and re.search(r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)",
                                  description, re.IGNORECASE)):
                names_by_video[video_id].append(name.strip())
    if returned_ids != set(descriptions):
        raise ValueError("O Ollama não retornou todos os IDs do lote; nenhum resultado foi salvo.")
    return {video_id: list(dict.fromkeys(names)) for video_id, names in names_by_video.items()}
