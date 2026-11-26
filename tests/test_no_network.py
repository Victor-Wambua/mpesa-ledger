"""The tool must never touch the network. Enforced two ways: at runtime and in the source."""

import ast
import socket
from pathlib import Path

import pytest

import mpesa_ledger
from mpesa_ledger.cli import main

FORBIDDEN = {
    "socket",
    "urllib",
    "http",
    "requests",
    "httpx",
    "aiohttp",
    "ftplib",
    "smtplib",
    "ssl",
    "xmlrpc",
}


def test_full_pipeline_runs_with_all_sockets_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def blocked(*_a: object, **_k: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "gethostbyname", blocked)

    d, h = tmp_path / "d", tmp_path / "d" / "home"
    steps = [
        ["demo", "--out", str(d)],
        [
            "--home",
            str(h),
            "import",
            str(d / "messages.xml"),
            str(d / "messages.csv"),
            str(d / "messages.txt"),
        ],
        ["--home", str(h), "categorise", "--suggest"],
        ["--home", str(h), "budget"],
        ["--home", str(h), "check"],
        ["--home", str(h), "insights"],
        ["--home", str(h), "reconcile", str(d / "invoices.csv"), "--out", str(tmp_path / "r.csv")],
        ["--home", str(h), "report", "--out", str(tmp_path / "r.html")],
        ["--home", str(h), "export", "--format", "csv", "--out", str(tmp_path / "e.csv")],
        ["--home", str(h), "export", "--format", "hledger", "--out", str(tmp_path / "e.j")],
        ["--home", str(h), "export", "--format", "beancount", "--out", str(tmp_path / "e.b")],
    ]
    for argv in steps:
        # budget/insights need config files the demo wrote; check exits 1 because the demo has gaps
        assert main(argv) in (0, 1), argv


def test_source_never_imports_network_modules() -> None:
    root = Path(mpesa_ledger.__file__).parent
    offenders = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [f"{path.name}: {n}" for n in names if n.split(".")[0] in FORBIDDEN]
    assert offenders == []
