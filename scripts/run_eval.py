"""Roda a suíte de avaliação com o provedor configurado no .env (mock por padrão).

Uso (PowerShell, na pasta do projeto):
    $env:PYTHONUTF8 = "1"
    .\\.venv\\Scripts\\python.exe scripts\\run_eval.py --out docs\\evidence\\eval-report.txt

Para medir o Gemini: LLM_PROVIDER=gemini e GEMINI_API_KEY no .env. Para fixar o mock,
defina LLM_PROVIDER=mock no ambiente, que tem prioridade sobre o .env.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import BASE_DIR  # noqa: E402
from app.dependencies import get_engine  # noqa: E402
from app.services.eval_suite import format_report, load_cases, run_suite  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=BASE_DIR / "data" / "eval_cases.json")
    parser.add_argument("--out", type=Path, help="arquivo onde salvar o relatório")
    args = parser.parse_args()

    engine = get_engine()
    engine.warm_up()  # carrega os modelos locais antes de medir o tempo
    report = format_report(run_suite(engine, load_cases(args.cases)))
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)
    if args.out:
        args.out.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
