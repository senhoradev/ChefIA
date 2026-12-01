"""O pop-up "A API por dentro" mostra trechos de código copiados do projeto, com o número da linha.

Este teste garante que cada trecho continua igual ao arquivo real, na linha indicada.
Se alguém editar um arquivo e as linhas mudarem, o teste diz qual `start` atualizar em demo.js.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEMO_JS = ROOT / "app" / "static" / "demo" / "demo.js"

BLOCK = re.compile(
    r'file: "(?P<file>[^"]+)", fn: "(?P<fn>[^"]*)", start: (?P<start>\d+), hl: [^\n]*\n\s*text: `(?P<text>.*?)`,\n',
    re.S,
)


def _snippets():
    found = [m.groupdict() for m in BLOCK.finditer(DEMO_JS.read_text(encoding="utf-8"))]
    return [pytest.param(s, id=f"{s['file']}:{s['fn']}") for s in found]


def test_every_code_snippet_of_the_demo_is_found():
    assert len(_snippets()) == 14


@pytest.mark.parametrize("snippet", _snippets())
def test_snippet_matches_the_source_file_at_the_given_line(snippet):
    source = (ROOT / snippet["file"]).read_text(encoding="utf-8").splitlines()
    lines = snippet["text"].splitlines()
    start = int(snippet["start"])
    actual = [line.rstrip() for line in source[start - 1 : start - 1 + len(lines)]]
    if actual != [line.rstrip() for line in lines]:
        where = next((n + 1 for n, line in enumerate(source) if line.rstrip() == lines[0].rstrip()), None)
        pytest.fail(
            f"{snippet['file']} ({snippet['fn']}): o trecho não está na linha {start}. "
            + (f"Ele começa na linha {where}: atualize `start` em demo.js." if where else "O texto mudou: atualize o trecho.")
        )
