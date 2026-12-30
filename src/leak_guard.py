"""Trava contra vazamento: no chat cego e no teste cego, o processo só abre os dados cegos.

Usa sys.addaudithook, que o Python chama a cada arquivo aberto, banco SQLite ou conexão de
rede. A regra é uma lista do que pode: qualquer outro arquivo de dados é recusado, mesmo
que o código do bot tente abri-lo por engano. A trava não pode ser desligada no processo.
"""
import os
import sys
from pathlib import Path
from typing import Iterable, List

DATA_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db", ".json", ".jsonl",
                 ".parquet", ".pkl", ".txt", ".md", ".bin"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class LeakError(RuntimeError):
    """O modo cego tentou ler algo fora dos dados cegos."""


class LeakGuard:
    def __init__(self, project_root, allowed: Iterable):
        self.root = self._real(project_root)
        self.allowed = {self._real(path) for path in allowed}
        self.violations: List[str] = []
        self.opened: List[str] = []

    @staticmethod
    def _real(path) -> str:
        return os.path.normcase(os.path.realpath(os.fspath(path)))

    def _is_data(self, path: str) -> bool:
        suffix = Path(path).suffix.lower()
        if path.startswith(self._real(sys.prefix) + os.sep) and self.root != self._real(sys.prefix):
            return False  # Arquivos do próprio Python (o ambiente virtual fica dentro do projeto).
        if path.startswith(self.root + os.sep):
            return suffix in DATA_SUFFIXES
        # Fora do projeto, o Python lê arquivos próprios (.txt, .json); planilhas e bancos não.
        return suffix in {".csv", ".tsv", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".parquet"}

    def _refuse(self, what: str):
        self.violations.append(what)
        raise LeakError(f"Bloqueado para evitar vazamento: tentativa de acessar {what}.")

    def check_file(self, path):
        if not isinstance(path, (str, bytes, os.PathLike)):
            return
        real = self._real(os.fsdecode(path))
        if not self._is_data(real):
            return
        # Um item permitido pode ser um arquivo ou uma pasta inteira.
        if real not in self.allowed and not any(real.startswith(item + os.sep) for item in self.allowed):
            self._refuse(real)
        if real not in self.opened:
            self.opened.append(real)

    def hook(self, event, args):
        if event == "open":
            self.check_file(args[0])
        elif event == "sqlite3.connect":
            self.check_file(args[0])
        elif event == "socket.connect":
            address = args[1]
            host = address[0] if isinstance(address, tuple) else address
            if host not in LOCAL_HOSTS:
                self._refuse(f"rede ({host})")
        elif event in ("subprocess.Popen", "os.system"):
            self._refuse(f"outro programa ({event})")

    def install(self):
        sys.addaudithook(self.hook)
        return self
