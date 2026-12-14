"""Colab GPU driver for Model-Climb `:inference` track (Alexandria dynamic MoE
norm-topk, 4-way A/B/C/D ablation, lambda sweep, adaptive recurrence, and blind
Placebo Improvement controls).

Always runs `runners/model_climb/preflight.py` offline at 0 CU before allocating
any Colab runtime. Passing `--dry-run` validates the study, materializes all
blinded SGLang hooks and the 100-CU phased plan locally, and exits with 0 CU spent.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

MODEL_CLIMB_RUNNER = Path(__file__).resolve().parent.parent / "model_climb"
BUILTIN_RECIPES_DIR = MODEL_CLIMB_RUNNER / "recipes"
if str(MODEL_CLIMB_RUNNER) not in sys.path:
    sys.path.insert(0, str(MODEL_CLIMB_RUNNER))

from preflight import check_study  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Colab GPU / dry-run driver for Model-Climb :inference track.")
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--title", default="Inference-Time Optimization Climb")
    parser.add_argument("--statement", required=True)
    parser.add_argument("--gpu", default="G4", choices=("auto", "L4", "G4", "A100", "H100"))
    parser.add_argument("--max-cu", type=float, default=100.0)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--improvement-bar", type=float, default=3.0)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--recipe-dir", type=Path, default=BUILTIN_RECIPES_DIR)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Validate study and materialize hooks locally (0 CU spent)")
    args = parser.parse_args(argv)

    study_dir = args.study.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    intake = check_study(study_dir)
    if not intake["usable"]:
        raise SystemExit(f"Study failed offline preflight gate (0 CU spent): {intake['findings']}")
    if intake["track"] != "inference":
        raise SystemExit(f"run_inference_opt.py requires track='inference', got {intake['track']!r}")

    recipe_entry = args.recipe_dir.resolve() / "run_inference_opt_recipe.py"
    if not recipe_entry.is_file():
        raise SystemExit(f"Missing inference recipe entrypoint: {recipe_entry}")

    cmd = [
        sys.executable,
        str(recipe_entry),
        "--study",
        str(study_dir / "study.json"),
        "--out-dir",
        str(out_dir / "plan"),
        "--max-cu",
        str(args.max_cu),
        "--dry-run",
    ]
    subprocess.run(cmd, check=True)

    if args.dry_run:
        plan_data = json.loads((out_dir / "plan" / "recipe_plan.json").read_text(encoding="utf-8"))
        report_payload = {
            "schema": "techtree-model-climb-inference-dryrun/1",
            "title": args.title,
            "statement": args.statement,
            "gpu": args.gpu,
            "max_cu": args.max_cu,
            "cu_spent": 0.0,
            "intake": intake,
            "plan": plan_data,
        }
        report_file = out_dir / args.report if not args.report.is_absolute() else args.report
        report_file.parent.mkdir(parents=True, exist_ok=True)
        report_file.write_text(json.dumps(report_payload, indent=2) + "\n", encoding="utf-8")
        return 0

    # Fail closed BEFORE allocating any ColabSession (0 CU spent) until an explicit
    # remote server/benchmark execution manifest is configured.
    raise RuntimeError(
        f"Remote Colab execution on {args.gpu} requires explicit operator dataset & server launch config "
        "(refusing to allocate a paid Colab VM); pass --dry-run for 0-CU offline validation and hook materialization."
    )


if __name__ == "__main__":
    raise SystemExit(main())
