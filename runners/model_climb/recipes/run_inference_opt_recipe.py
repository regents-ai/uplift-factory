"""Inference-Time Optimization Recipe (Four-Way Alexandria A/B/C/D + Lambda Sweep
+ Blind Placebo Improvement Controls).

Runs offline in `--dry-run` mode (0 CU spent) to materialize strictly blinded
SGLang hooks (zero `"placebo"` markers in `public_schedule.json` or `hooks/*.py`),
keep `auditor_private/sealed_unblinding_key.json` separated at `0o600`, and emit
the validated 100-CU plan.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

RUNNER_ROOT = Path(__file__).resolve().parent.parent
if str(RUNNER_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNNER_ROOT))

from hypothesis_registry import (  # noqa: E402
    PLAN_100_CU,
    build_alexandria_four_way_campaign,
    validate_campaign_budget,
)
from inference_opt import MoeRoutingSpec, generate_sglang_norm_topk_hook  # noqa: E402


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, indent=2) + "\n")


def materialize_blinded_hooks(
    campaign: dict[str, Any], out_dir: Path, *, base_k: int = 8
) -> list[dict[str, Any]]:
    hooks_dir = out_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    blinded = campaign["blinded"]
    executor_specs = dict(blinded.get("executor_specs") or {})
    emitted: list[dict[str, Any]] = []
    for entry in blinded["public_schedule"]:
        bid = str(entry["blind_id"])
        spec_dict = dict(executor_specs.get(bid) or {"kind": "stock", "k_train": base_k})
        kind = str(spec_dict.get("kind", "stock"))
        hook_spec = MoeRoutingSpec(
            kind=kind,
            k_train=int(spec_dict.get("k_train", base_k)),
            k_exec=int(spec_dict.get("k_exec", base_k)),
            k_norm=int(spec_dict.get("k_norm", base_k)),
            gain_only=bool(spec_dict.get("gain_only", False)),
            gain_k=int(spec_dict.get("gain_k", max(base_k * 2, 16))),
            extra_lambda=float(spec_dict.get("extra_lambda", 1.0)),
            router_temp=float(spec_dict.get("router_temp", 1.0)),
            mass_threshold=spec_dict.get("mass_threshold"),
            entropy_threshold=spec_dict.get("entropy_threshold"),
            k_max=int(spec_dict.get("k_max", max(int(spec_dict.get("k_exec", base_k * 2)), base_k * 2))),
        )
        src = generate_sglang_norm_topk_hook(hook_spec, blind_id=bid)
        hook_file = hooks_dir / f"{bid}.py"
        hook_file.write_text(src, encoding="utf-8")
        emitted.append({
            "blind_id": bid,
            "hook_path": str(hook_file.relative_to(out_dir)),
            "sha256": hashlib.sha256(src.encode("utf-8")).hexdigest(),
        })
    return emitted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Materialize & validate inference-time optimization hooks + blind placebo campaign."
    )
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--max-cu", type=float, default=100.0)
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--dry-run", action="store_true", help="Validate and emit hooks locally at 0 CU")
    args = parser.parse_args(argv)

    study = json.loads(args.study.read_text(encoding="utf-8"))
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    budget = validate_campaign_budget(PLAN_100_CU, max_cu=args.max_cu)
    if not budget["valid"]:
        raise SystemExit(f"Campaign budget check failed: {budget['findings']}")

    raw_int = study.get("inference_intervention") if isinstance(study.get("inference_intervention"), dict) else {}
    base_k = int(raw_int.get("k_train", 8))

    campaign = build_alexandria_four_way_campaign(
        seed=args.seed, include_lambda_sweep=True, include_placebos=True
    )
    hooks = materialize_blinded_hooks(campaign, out_dir, base_k=base_k)

    # Evaluator-visible schedule: strictly scrubbed of execution_spec and placebo metadata.
    (out_dir / "public_schedule.json").write_text(
        json.dumps(
            {
                "schema_version": "techtree.blinded-schedule.v1",
                "public_schedule": campaign["blinded"]["public_schedule"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    # Auditor-private unblinding key stored separately with 0o600 permissions.
    _write_private_json(out_dir / "auditor_private" / "sealed_unblinding_key.json", campaign["blinded"])

    summary = {
        "schema": "techtree.inference-opt-recipe.v1",
        "dry_run": args.dry_run,
        "cu_spent": 0.0,
        "model_config_id": study.get("model_config_id"),
        "budget": budget,
        "hooks_emitted": len(hooks),
        "hooks": hooks,
    }
    (out_dir / "recipe_plan.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
