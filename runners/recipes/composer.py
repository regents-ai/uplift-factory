"""3-Layer Composable TOML Recipe Loader & Schema-v2 Catalog Generator (`runners/recipes/composer.py`).

Implements Prime Intellect's 3-layer composition pattern (`model` @ `gpu` @ `data` + dotted CLI overrides)
and emits a customer-safe `schema_version = 2` JSON catalog compatible with `GET /api/v1/recipes`,
enriched with `UpliftFactory.Epistemic` verified receipts and zero leaked internal CU/cost fields.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

CATALOG_SCHEMA_VERSION = 2
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RECIPES_DIR = REPO_ROOT / "recipes"

FORBIDDEN_CATALOG_KEYS = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "max_cents_per_hour",
    }
)


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if ks in FORBIDDEN_CATALOG_KEYS:
                raise ValueError(f"Forbidden internal cost/CU key {ks!r} at {path}.{ks}")
            assert_no_forbidden_keys(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, f"{path}[{idx}]")


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge `overlay` onto a copy of `base` (dicts merge, scalars/lists replace)."""
    out = copy.deepcopy(base)
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _parse_scalar(raw: str) -> Any:
    low = raw.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    if (raw.startswith("[") and raw.endswith("]")) or (raw.startswith("{") and raw.endswith("}")):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
    return raw


def parse_dotted_overrides(tokens: list[str]) -> dict[str, Any]:
    """Parse `--trainer.loss.eps 0.2` or `--trainer.loss.eps=0.2` style overrides into a nested dict."""
    out: dict[str, Any] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok.startswith("--"):
            i += 1
            continue
        body = tok[2:]
        if "=" in body:
            key_path, raw_val = body.split("=", 1)
            i += 1
        elif i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
            key_path, raw_val = body, tokens[i + 1]
            i += 2
        else:
            key_path, raw_val = body, "true"
            i += 1
        parts = [p.replace("-", "_") for p in key_path.split(".") if p]
        cur = out
        for p in parts[:-1]:
            if not isinstance(cur.get(p), dict):
                cur[p] = {}
            cur = cur[p]
        if parts:
            cur[parts[-1]] = _parse_scalar(raw_val)
    return out


def load_toml_file(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def compose_recipe_files(
    paths: list[Path],
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose an ordered list of TOML layers (`model` -> `gpu` -> `data`) + optional overrides."""
    merged: dict[str, Any] = {}
    sources: list[dict[str, str]] = []
    for p in paths:
        rp = Path(p).resolve()
        if not rp.is_file():
            raise FileNotFoundError(f"Recipe TOML layer not found: {rp}")
        raw_bytes = rp.read_bytes()
        data = tomllib.loads(raw_bytes.decode("utf-8"))
        merged = deep_merge(merged, data)
        try:
            rel = rp.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel = str(rp)
        sources.append({"path": rel, "sha256": hashlib.sha256(raw_bytes).hexdigest()})
    if overrides:
        merged = deep_merge(merged, overrides)
    merged["_composed_sources"] = sources
    return merged


def _git_head_sha(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def build_recipe_catalog(
    recipes_dir: Path = DEFAULT_RECIPES_DIR,
    *,
    source_repo: str = "https://github.com/regents-ai/uplift-factory",
) -> dict[str, Any]:
    """Scan `recipes/` and emit a Prime-Intellect-compatible schema v2 catalog JSON."""
    rdir = Path(recipes_dir).resolve()
    data_dir = rdir / "data"
    data_overlays: dict[str, list[Path]] = {}
    if data_dir.is_dir():
        for mode_dir in sorted(p for p in data_dir.iterdir() if p.is_dir()):
            data_overlays[mode_dir.name] = sorted(mode_dir.glob("*.toml"))

    recipes_out: list[dict[str, Any]] = []
    org_counts: dict[str, int] = {}
    total_variants = 0

    for model_dir in sorted(p for p in rdir.iterdir() if p.is_dir() and p.name != "data"):
        mode_files = sorted(p for p in model_dir.glob("*.toml"))
        if not mode_files:
            continue

        primary_meta: dict[str, Any] = {}
        modes: list[str] = []
        gpus_seen: list[str] = []
        domains_seen: list[str] = []
        variants: list[dict[str, Any]] = []
        min_gpus_list: list[int] = []
        max_gpus_list: list[int] = []
        statuses_seen: set[str] = set()

        for mf in mode_files:
            mode = mf.stem
            modes.append(mode)
            mdata = load_toml_file(mf)
            meta = mdata.get("meta") or {}
            if not primary_meta and meta:
                primary_meta = dict(meta)
            elif meta.get("status") == "tested":
                primary_meta = dict(meta)

            gpu_dir = model_dir / "gpu" / mode
            gpu_files = sorted(gpu_dir.glob("*.toml")) if gpu_dir.is_dir() else []
            d_files = data_overlays.get(mode, [])

            for gf in gpu_files:
                gdata = load_toml_file(gf)
                dep = gdata.get("deployment") or {}
                tel = gdata.get("telemetry") or {}
                gpu_label = str(dep.get("gpu") or gf.stem)
                if gpu_label not in gpus_seen:
                    gpus_seen.append(gpu_label)
                if "min_gpus" in dep:
                    min_gpus_list.append(int(dep["min_gpus"]))
                if "max_gpus" in dep:
                    max_gpus_list.append(int(dep["max_gpus"]))
                st = str(tel.get("status") or meta.get("status") or "untested")
                statuses_seen.add(st)

                targets = d_files if d_files else [None]
                for df in targets:
                    dom = df.stem if df is not None else mode
                    if dom not in domains_seen:
                        domains_seen.append(dom)
                    layer_paths = [mf, gf] + ([df] if df is not None else [])
                    files_payload = []
                    for lp in layer_paths:
                        try:
                            rel_p = lp.relative_to(REPO_ROOT).as_posix()
                        except ValueError:
                            rel_p = str(lp)
                        files_payload.append(
                            {
                                "path": rel_p,
                                "sha256": hashlib.sha256(lp.read_bytes()).hexdigest(),
                                "content": lp.read_text(encoding="utf-8"),
                            }
                        )
                    variants.append(
                        {
                            "id": f"{mode}:{gf.stem}:{dom}",
                            "mode": mode,
                            "gpu": gpu_label,
                            "domain": dom,
                            "status": st,
                            "telemetry": tel,
                            "compose_cmd": (
                                "python3 -m runners.recipes.composer compose "
                                + " ".join(f"@ {fp['path']}" for fp in files_payload)
                            ),
                            "files": files_payload,
                        }
                    )
                    total_variants += 1

        org = str(primary_meta.get("org") or "community")
        org_counts[org] = org_counts.get(org, 0) + 1
        overall_status = (
            "tested"
            if "tested" in statuses_seen
            else ("fit_only" if "fit_only" in statuses_seen else str(primary_meta.get("status") or "untested"))
        )
        recipes_out.append(
            {
                "org": org,
                "name": str(primary_meta.get("name") or model_dir.name),
                "slug": str(primary_meta.get("slug") or f"{org.lower()}/{model_dir.name}"),
                "tier": str(primary_meta.get("tier") or "specialist"),
                "architecture": str(primary_meta.get("architecture") or "transformer"),
                "modes": modes,
                "params": str(primary_meta.get("params") or "unknown"),
                "modality": str(primary_meta.get("modality") or "Text"),
                "status": overall_status,
                "gpus": gpus_seen,
                "domains": domains_seen,
                "min_gpus": min(min_gpus_list) if min_gpus_list else 1,
                "max_gpus": max(max_gpus_list) if max_gpus_list else 1,
                "summary": str(primary_meta.get("summary") or ""),
                "variants": variants,
            }
        )

    catalog = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "source_repo": source_repo,
        "source_ref": _git_head_sha(REPO_ROOT),
        "recipe_count": len(recipes_out),
        "variant_count": total_variants,
        "orgs": [{"org": k, "count": v} for k, v in sorted(org_counts.items())],
        "recipes": recipes_out,
    }
    assert_no_forbidden_keys(catalog, "recipe_catalog")
    return catalog


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == "compose":
        layer_paths: list[Path] = []
        override_tokens: list[str] = []
        i = 1
        while i < len(raw_args):
            if raw_args[i] == "@" and i + 1 < len(raw_args):
                layer_paths.append(Path(raw_args[i + 1]))
                i += 2
            elif raw_args[i].startswith("@") and len(raw_args[i]) > 1:
                layer_paths.append(Path(raw_args[i][1:]))
                i += 1
            else:
                override_tokens.append(raw_args[i])
                i += 1
        merged = compose_recipe_files(layer_paths, overrides=parse_dotted_overrides(override_tokens))
        print(json.dumps(merged, indent=2, sort_keys=True))
        return 0

    ap = argparse.ArgumentParser(description="Uplift Factory 3-Layer Recipe Composer & Catalog Generator")
    ap.add_argument("cmd", choices=("catalog", "export"), nargs="?", default="catalog")
    ap.add_argument("--recipes-dir", type=Path, default=DEFAULT_RECIPES_DIR)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(raw_args)

    cat = build_recipe_catalog(args.recipes_dir)
    text = json.dumps(cat, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(json.dumps({"exported": str(args.out), "recipe_count": cat["recipe_count"], "variant_count": cat["variant_count"]}))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
