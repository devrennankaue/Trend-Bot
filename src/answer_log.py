"""Registro das respostas do modo cego para a verificação manual contra as métricas."""
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

CITATION = re.compile(r"\[Vídeo ID:\s*([^\]]+)\]")


def _git_commit(root: Path) -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True,
                                text=True, timeout=5, check=False)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def answer_type(route: str, estimate: bool) -> str:
    if estimate:
        return "estimativa"
    if route in {"corpus_metrics", "topic_explanations"}:
        return "contagem"
    return "analise"


class AnswerLog:
    """Grava cada pergunta e resposta numa linha JSON, só por acréscimo."""

    def __init__(self, directory, model: str = "", corpus_manifest: Optional[Path] = None,
                 project_root: Optional[Path] = None, session: Optional[str] = None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.session = session or datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = self.directory / f"sessao_{self.session}.jsonl"
        self.count = 0
        corpus_hash = ""
        if corpus_manifest and Path(corpus_manifest).exists():
            corpus_hash = json.loads(Path(corpus_manifest).read_text(encoding="utf-8")).get(
                "sha256_corpus_cego", "")
        self.context = {"modelo": model, "sha256_corpus_cego": corpus_hash,
                        "commit": _git_commit(project_root) if project_root else ""}

    def record(self, question: str, answer: str, route: str, estimate: bool, mode: str,
               details: Optional[dict] = None, ranking: Optional[dict] = None):
        self.count += 1
        entry = {"sessao": self.session, "n": self.count,
                 "horario": datetime.now().isoformat(timespec="seconds"),
                 "modo": mode, "rota": route, "tipo": answer_type(route, estimate),
                 "pergunta": question, "resposta": answer,
                 "ids_citados": list(dict.fromkeys(CITATION.findall(answer))), **self.context}
        if ranking:
            # Vídeos do tema, lidos e escolhidos: scripts/ver_gabarito.py compara com as views reais.
            entry["ranking"] = ranking
        if details:
            # Rota, tempos e, quando houver, o rascunho rejeitado e o motivo.
            entry["diagnostico"] = {key: value for key, value in details.items() if key != "route"}
        with open(self.path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def close(self):
        """Registra o hash da sessão; a exportação recusa arquivos alterados depois disso."""
        if not self.path.exists():
            return None
        digest = file_sha256(self.path)
        manifest = self.directory / "manifesto.csv"
        new_file = not manifest.exists()
        with open(manifest, "a", encoding="utf-8") as manifest_file:
            if new_file:
                manifest_file.write("arquivo,respostas,sha256,fechado_em\n")
            manifest_file.write(f"{self.path.name},{self.count},{digest},"
                                f"{datetime.now().isoformat(timespec='seconds')}\n")
        return digest
