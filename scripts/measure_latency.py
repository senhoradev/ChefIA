"""Mede a latência do motor com os casos de avaliação, por etapa (TACO, modelo) e com cache.

Uso (PowerShell, na pasta do projeto):
    $env:PYTHONUTF8 = "1"
    .\\.venv\\Scripts\\python.exe scripts\\measure_latency.py --passes 2
    .\\.venv\\Scripts\\python.exe scripts\\measure_latency.py --simulate-ms 800 --budget 0.5 --no-cache

Usa o provedor do .env. --simulate-ms acrescenta uma espera fixa a cada chamada do modelo,
para ver o efeito do cache e do limite da correção sem gastar cota do Gemini.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import BASE_DIR  # noqa: E402
from app.dependencies import get_engine  # noqa: E402
from app.services.eval_suite import load_cases  # noqa: E402
from app.services.latency_bench import SlowLLM, format_latency, run_latency  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=BASE_DIR / "data" / "eval_cases.json")
    parser.add_argument("--passes", type=int, default=2, help="vezes que cada caso roda (a 2ª mostra o cache)")
    parser.add_argument("--simulate-ms", type=float, default=0, help="espera extra por chamada do modelo")
    parser.add_argument("--budget", type=float, help="limite em segundos para pedir a correção")
    parser.add_argument("--no-cache", action="store_true", help="desliga o cache de respostas do modelo")
    parser.add_argument("--title", default="ChefIA latency report")
    parser.add_argument("--out", type=Path, help="arquivo onde salvar o relatório")
    args = parser.parse_args()

    engine = get_engine()
    engine.warm_up()  # carrega os modelos locais antes de medir o tempo
    if args.simulate_ms:
        engine.llm = SlowLLM(engine.llm, args.simulate_ms / 1000)
    if args.budget is not None:
        engine.correction_budget_s = args.budget
    if args.no_cache:
        engine.cache_size = 0

    report = format_latency(run_latency(engine, load_cases(args.cases), args.passes), args.title)
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)
    if args.out:
        args.out.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
