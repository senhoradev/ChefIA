"""Roda os casos de app/data/rag_cases.json com a guarda, o ChromaDB, o BERTScore e o NLI reais.

Uso (PowerShell, na pasta do projeto):
    $env:PYTHONUTF8 = "1"
    .\\.venv\\Scripts\\python.exe scripts\\run_rag_eval.py --out docs\\evidence\\rag-eval-report.txt

O modelo de texto é o do .env (mock ou gemini). Na primeira execução os modelos BERT e NLI
são baixados do Hugging Face, o que leva alguns minutos.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import BASE_DIR  # noqa: E402
from app.dependencies import get_engine  # noqa: E402
from app.services.rag_eval import format_report, load_cases, run_suite  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=BASE_DIR / "data" / "rag_cases.json")
    parser.add_argument("--out", type=Path, help="arquivo onde salvar o relatório")
    args = parser.parse_args()

    engine = get_engine()
    engine.warm_up()  # carrega os modelos locais antes de medir o tempo
    report = format_report(run_suite(engine, load_cases(args.cases)), engine.llm.name)
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)
    if args.out:
        args.out.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
