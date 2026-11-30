"""Package verified Skills into `agentskills.io` / `NVIDIA/skills` layout with
Hybrid Post-Quantum Detached Manifest Signatures (`ED25519` + NIST FIPS 205
`SLH-DSA-SHA2-128f`).

Produces a portable Skill & Plugin bundle installable across Claude Code,
Codex, Cursor, Hermes, and OpenClaw without altering Uplift Factory's fixed
`uplift-package/1` or `uplift-package/2` customer archive contracts:

    <out>/
      SKILL.md                  validated Skill with YAML frontmatter
      skill-card.md             provenance, scope, security posture & pass bar
      BENCHMARK.md              verifiable before/after metrics & model digest
      evals/evals.json          Tier-3 structured evaluation cases
      .claude-plugin/
        plugin.json             agent-plugins.org / Claude Code / Cursor descriptor
      MANIFEST.sha256.json      sorted canonical SHA-256 inventory of all bundle files
      skill.pq.sig.json         detached Hybrid PQ signature (ED25519 + SLH-DSA-SHA2-128f)

Uses system OpenSSL 3.5+ (`ED25519` + `SLH-DSA-SHA2-128f` / optional `ML-DSA-65`)
with zero third-party Python dependencies. Verification is strictly fail-closed:
BOTH the classical and post-quantum signatures must verify over the canonical
manifest bytes, every listed file's SHA-256 must match, and any extra or
missing file causes rejection.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BUNDLE_SCHEMA = "techtree-agentskill/1"
SIG_SCHEMA = "techtree-pq-sig/1"
DEFAULT_PQ_ALG = "SLH-DSA-SHA2-128f"
ALLOWED_PQ_ALGS = ("SLH-DSA-SHA2-128f", "SLH-DSA-SHA2-128s", "ML-DSA-65", "ML-DSA-87")
FORBIDDEN_CUSTOMER_STRINGS = ("uplift-factory", "uplift_factory", "upliftfactory", "uplift factory")


def _run_openssl(args: list[str], *, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    openssl_bin = shutil.which("openssl")
    if not openssl_bin:
        raise RuntimeError("openssl binary not found on PATH")
    proc = subprocess.run([openssl_bin, *args], input=input_bytes, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"openssl {' '.join(args[:3])} failed (exit {proc.returncode}): {err}")
    return proc


def generate_hybrid_keypair(out_dir: Path, *, pq_alg: str = DEFAULT_PQ_ALG) -> dict[str, Path]:
    """Generate a Hybrid Ed25519 + NIST Post-Quantum signing keypair via OpenSSL."""
    if pq_alg not in ALLOWED_PQ_ALGS:
        raise ValueError(f"Unsupported PQ algorithm {pq_alg!r}; choose from {ALLOWED_PQ_ALGS}")
    out_dir.mkdir(parents=True, exist_ok=True)
    ed_priv = out_dir / "ed25519.key.pem"
    ed_pub = out_dir / "ed25519.pub.pem"
    pq_priv = out_dir / f"{pq_alg.lower()}.key.pem"
    pq_pub = out_dir / f"{pq_alg.lower()}.pub.pem"

    _run_openssl(["genpkey", "-algorithm", "ED25519", "-out", str(ed_priv)])
    _run_openssl(["pkey", "-in", str(ed_priv), "-pubout", "-out", str(ed_pub)])
    _run_openssl(["genpkey", "-algorithm", pq_alg, "-out", str(pq_priv)])
    _run_openssl(["pkey", "-in", str(pq_priv), "-pubout", "-out", str(pq_pub)])
    ed_priv.chmod(0o600)
    pq_priv.chmod(0o600)
    return {
        "ed25519_private": ed_priv,
        "ed25519_public": ed_pub,
        "pq_private": pq_priv,
        "pq_public": pq_pub,
    }


def _parse_frontmatter(skill_md: str) -> dict[str, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", skill_md, re.S)
    if not m:
        return {}
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta


def _load_eval_cases(cases_dir: Path | None) -> list[dict[str, Any]]:
    if not cases_dir or not cases_dir.exists():
        return []
    cases: list[dict[str, Any]] = []
    files = [cases_dir] if cases_dir.is_file() else sorted(cases_dir.glob("*.json"))
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            for idx, item in enumerate(data):
                if isinstance(item, dict):
                    cases.append({"id": item.get("id", f"{path.stem}-{idx}"), **item})
        elif isinstance(data, dict):
            cases.append({"id": data.get("id", path.stem), **data})
    return cases


def _assert_customer_safe(root: Path) -> None:
    """Enforce Techtree customer package hygiene: never leak internal factory branding."""
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace").lower()
        for forbidden in FORBIDDEN_CUSTOMER_STRINGS:
            if forbidden in text:
                raise ValueError(
                    f"Customer-safe check failed: {file_path.relative_to(root)} contains forbidden token {forbidden!r}"
                )


def _compute_manifest(bundle_dir: Path) -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    for path in sorted(bundle_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(bundle_dir).as_posix()
        if rel in {"MANIFEST.sha256.json", "skill.pq.sig.json"}:
            continue
        raw = path.read_bytes()
        files[rel] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        }
    return {
        "schema": BUNDLE_SCHEMA,
        "files": files,
    }


def _canonical_json(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sign_bundle(
    bundle_dir: Path,
    *,
    ed25519_key: Path,
    pq_key: Path,
    pq_alg: str = DEFAULT_PQ_ALG,
    signer_id: str = "techtree-release-authority",
) -> Path:
    """Compute canonical MANIFEST.sha256.json and sign with ED25519 + NIST PQ algorithm."""
    if pq_alg not in ALLOWED_PQ_ALGS:
        raise ValueError(f"Unsupported PQ algorithm {pq_alg!r}")
    manifest = _compute_manifest(bundle_dir)
    manifest_bytes = _canonical_json(manifest)
    manifest_path = bundle_dir / "MANIFEST.sha256.json"
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

    with tempfile.TemporaryDirectory(prefix="techtree-pq-sign-") as tmp:
        tmp_path = Path(tmp)
        msg_file = tmp_path / "manifest.bin"
        ed_sig_file = tmp_path / "ed25519.sig"
        pq_sig_file = tmp_path / "pq.sig"
        ed_pub_file = tmp_path / "ed25519.pub.pem"
        pq_pub_file = tmp_path / "pq.pub.pem"
        msg_file.write_bytes(manifest_bytes)

        _run_openssl(["pkeyutl", "-sign", "-inkey", str(ed25519_key), "-rawin", "-in", str(msg_file), "-out", str(ed_sig_file)])
        _run_openssl(["pkeyutl", "-sign", "-inkey", str(pq_key), "-rawin", "-in", str(msg_file), "-out", str(pq_sig_file)])
        _run_openssl(["pkey", "-in", str(ed25519_key), "-pubout", "-out", str(ed_pub_file)])
        _run_openssl(["pkey", "-in", str(pq_key), "-pubout", "-out", str(pq_pub_file)])

        ed_pub_pem = ed_pub_file.read_text(encoding="utf-8")
        pq_pub_pem = pq_pub_file.read_text(encoding="utf-8")

        sig_doc = {
            "schema": SIG_SCHEMA,
            "signer_id": signer_id,
            "signed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "manifest_file": "MANIFEST.sha256.json",
            "manifest_sha256": manifest_sha256,
            "hybrid_policy": "both_required_fail_closed",
            "signatures": {
                "classical": {
                    "algorithm": "ED25519",
                    "public_key_sha256": hashlib.sha256(ed_pub_pem.encode("utf-8")).hexdigest(),
                    "signature_b64": base64.b64encode(ed_sig_file.read_bytes()).decode("ascii"),
                },
                "post_quantum": {
                    "algorithm": pq_alg,
                    "nist_standard": "FIPS-205" if pq_alg.startswith("SLH-DSA") else "FIPS-204",
                    "public_key_sha256": hashlib.sha256(pq_pub_pem.encode("utf-8")).hexdigest(),
                    "signature_b64": base64.b64encode(pq_sig_file.read_bytes()).decode("ascii"),
                },
            },
        }

    sig_path = bundle_dir / "skill.pq.sig.json"
    sig_path.write_text(json.dumps(sig_doc, indent=2) + "\n", encoding="utf-8")
    return sig_path


def verify_bundle(
    bundle_dir: Path,
    *,
    ed25519_pub: Path,
    pq_pub: Path,
) -> dict[str, Any]:
    """Fail-closed verification of file inventory + BOTH ED25519 and PQ signatures."""
    manifest_path = bundle_dir / "MANIFEST.sha256.json"
    sig_path = bundle_dir / "skill.pq.sig.json"
    errors: list[str] = []

    if not manifest_path.is_file():
        return {"ok": False, "errors": ["missing MANIFEST.sha256.json"]}
    if not sig_path.is_file():
        return {"ok": False, "errors": ["missing skill.pq.sig.json"]}

    manifest_bytes = manifest_path.read_bytes()
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    sig_doc = json.loads(sig_path.read_text(encoding="utf-8"))

    if sig_doc.get("schema") != SIG_SCHEMA:
        errors.append(f"unexpected signature schema: {sig_doc.get('schema')}")
    if sig_doc.get("manifest_sha256") != manifest_sha256:
        errors.append("manifest_sha256 mismatch between skill.pq.sig.json and MANIFEST.sha256.json")

    # 1. Verify exact file inventory (no missing, modified, or extra injected files).
    actual = _compute_manifest(bundle_dir)["files"]
    expected = manifest.get("files") or {}
    for rel, meta in expected.items():
        if rel not in actual:
            errors.append(f"missing manifest file: {rel}")
        elif actual[rel]["sha256"] != meta.get("sha256") or actual[rel]["bytes"] != meta.get("bytes"):
            errors.append(f"file hash/size mismatch: {rel}")
    for rel in actual:
        if rel not in expected:
            errors.append(f"unexpected unmanifested file: {rel}")

    # 2. Verify BOTH classical ED25519 and Post-Quantum signatures via OpenSSL.
    sigs = sig_doc.get("signatures") or {}
    classical = sigs.get("classical") or {}
    pq = sigs.get("post_quantum") or {}
    pq_alg = str(pq.get("algorithm") or "")
    if pq_alg not in ALLOWED_PQ_ALGS:
        errors.append(f"unsupported PQ algorithm in signature: {pq_alg!r}")

    classical_ok = False
    pq_ok = False
    with tempfile.TemporaryDirectory(prefix="techtree-pq-verify-") as tmp:
        tmp_path = Path(tmp)
        msg_file = tmp_path / "manifest.bin"
        msg_file.write_bytes(manifest_bytes)

        try:
            ed_sig_file = tmp_path / "ed.sig"
            ed_sig_file.write_bytes(base64.b64decode(classical["signature_b64"], validate=True))
            _run_openssl(
                ["pkeyutl", "-verify", "-pubin", "-inkey", str(ed25519_pub), "-rawin", "-in", str(msg_file), "-sigfile", str(ed_sig_file)]
            )
            classical_ok = True
        except Exception as exc:
            errors.append(f"ED25519 verification failed: {exc}")

        try:
            pq_sig_file = tmp_path / "pq.sig"
            pq_sig_file.write_bytes(base64.b64decode(pq["signature_b64"], validate=True))
            _run_openssl(
                ["pkeyutl", "-verify", "-pubin", "-inkey", str(pq_pub), "-rawin", "-in", str(msg_file), "-sigfile", str(pq_sig_file)]
            )
            pq_ok = True
        except Exception as exc:
            errors.append(f"{pq_alg or 'PQ'} verification failed: {exc}")

    return {
        "ok": len(errors) == 0 and classical_ok and pq_ok,
        "classical_verified": classical_ok,
        "post_quantum_verified": pq_ok,
        "post_quantum_algorithm": pq_alg,
        "files_verified": len(expected),
        "manifest_sha256": manifest_sha256,
        "errors": errors,
    }


def build_agentskills_bundle(
    *,
    skill_dir: Path,
    out_dir: Path,
    cases_dir: Path | None = None,
    benchmark: dict[str, Any] | None = None,
    version: str = "1.0.0",
    customer_safe: bool = True,
) -> Path:
    """Emit an `agentskills.io` + `NVIDIA/skills`-compatible directory."""
    skill_md_path = skill_dir / "SKILL.md"
    if not skill_md_path.is_file():
        raise FileNotFoundError(f"SKILL.md not found in {skill_dir}")
    skill_md = skill_md_path.read_text(encoding="utf-8")
    meta = _parse_frontmatter(skill_md)
    slug = meta.get("name") or skill_dir.name
    description = meta.get("description") or f"Techtree verified skill: {slug}"

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    # 1. Copy SKILL.md and any companion reference files (excluding hidden/git dirs).
    for item in sorted(skill_dir.rglob("*")):
        rel = item.relative_to(skill_dir)
        if any(part.startswith(".") for part in rel.parts):
            continue
        dest = out_dir / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)

    # 2. Emit Tier-3 evals/evals.json compatible with agentskills.io & NVIDIA/skills.
    cases = _load_eval_cases(cases_dir)
    evals_dir = out_dir / "evals"
    evals_dir.mkdir(exist_ok=True)
    evals_doc = {
        "schema": "agentskills-evals/1",
        "skill": slug,
        "case_count": len(cases),
        "cases": cases,
    }
    (evals_dir / "evals.json").write_text(json.dumps(evals_doc, indent=2) + "\n", encoding="utf-8")

    # 3. Emit skill-card.md (NVIDIA/skills governance card).
    bench = benchmark or {}
    baseline_rate = bench.get("baseline_pass_rate")
    selected_rate = bench.get("selected_pass_rate")
    pass_bar = bench.get("pass_bar")
    model_name = bench.get("model", "local-verified")
    p_value = bench.get("p_value")
    card_md = "\n".join(
        [
            f"# Skill Card: `{slug}`",
            "",
            f"- **Version:** `{version}`",
            "- **Standard:** `agentskills.io` + `agent-plugins.org`",
            f"- **Description:** {description}",
            f"- **Evaluation Cases:** `{len(cases)}` held-out cases (`evals/evals.json`)",
            "- **Signature Policy:** Hybrid Post-Quantum (`ED25519` + NIST FIPS 205 `SLH-DSA-SHA2-128f`, fail-closed)",
            "- **Security Posture:** Offline verifiable; zero hidden telemetry; manifest-pinned SHA-256 inventory.",
            "",
            "## Verification Summary",
            "",
            f"- **Target Model:** `{model_name}`",
            f"- **Baseline Pass Rate:** `{baseline_rate if baseline_rate is not None else 'n/a'}`",
            f"- **Verified Skill Pass Rate:** `{selected_rate if selected_rate is not None else 'n/a'}`",
            f"- **Agreed Pass Bar:** `{pass_bar if pass_bar is not None else 'n/a'}`",
            f"- **Exact p-value:** `{p_value if p_value is not None else 'n/a'}`",
            "",
        ]
    )
    (out_dir / "skill-card.md").write_text(card_md, encoding="utf-8")

    # 4. Emit BENCHMARK.md (signed alongside SKILL.md and evals.json).
    bench_lines = [
        f"# Benchmark Report: `{slug}`",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| Skill | `{slug}` (`v{version}`) |",
        f"| Target Model | `{model_name}` |",
        f"| Held-Out Cases | `{len(cases)}` |",
        f"| Baseline Pass Rate | `{baseline_rate if baseline_rate is not None else 'n/a'}` |",
        f"| Selected Skill Pass Rate | `{selected_rate if selected_rate is not None else 'n/a'}` |",
        f"| Pass Bar | `{pass_bar if pass_bar is not None else 'n/a'}` |",
        f"| Exact p-value | `{p_value if p_value is not None else 'n/a'}` |",
    ]
    if "brier_score" in bench:
        bench_lines.append(f"| Brier Score | `{bench['brier_score']}` |")
    if "crps" in bench:
        bench_lines.append(f"| CRPS | `{bench['crps']}` |")
    if "autofa_cheating_clean" in bench:
        bench_lines.append(f"| AutoFA Cheating Preflight | `{'clean' if bench['autofa_cheating_clean'] else 'flagged'}` |")
    bench_lines.append("")
    (out_dir / "BENCHMARK.md").write_text("\n".join(bench_lines), encoding="utf-8")

    # 5. Emit .claude-plugin/plugin.json for Claude Code / Cursor / Codex / Hermes syndication.
    plugin_dir = out_dir / ".claude-plugin"
    plugin_dir.mkdir(exist_ok=True)
    plugin_manifest = {
        "name": slug,
        "version": version,
        "description": description,
        "skills": ["./"],
        "evals": "./evals/evals.json",
        "benchmark": "./BENCHMARK.md",
        "signature": "./skill.pq.sig.json",
    }
    (plugin_dir / "plugin.json").write_text(json.dumps(plugin_manifest, indent=2) + "\n", encoding="utf-8")

    if customer_safe:
        _assert_customer_safe(out_dir)
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build, Hybrid-PQ-sign, and verify agentskills.io Skill bundles.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gen = sub.add_parser("keygen", help="Generate Hybrid ED25519 + NIST PQ keypair")
    p_gen.add_argument("--out", type=Path, required=True)
    p_gen.add_argument("--pq-alg", default=DEFAULT_PQ_ALG, choices=ALLOWED_PQ_ALGS)

    p_pkg = sub.add_parser("package", help="Build and sign an agentskills.io bundle")
    p_pkg.add_argument("--skill", type=Path, required=True)
    p_pkg.add_argument("--out", type=Path, required=True)
    p_pkg.add_argument("--cases", type=Path)
    p_pkg.add_argument("--benchmark-json", type=Path)
    p_pkg.add_argument("--version", default="1.0.0")
    p_pkg.add_argument("--ed25519-key", type=Path, required=True)
    p_pkg.add_argument("--pq-key", type=Path, required=True)
    p_pkg.add_argument("--pq-alg", default=DEFAULT_PQ_ALG, choices=ALLOWED_PQ_ALGS)
    p_pkg.add_argument("--signer-id", default="techtree-release-authority")

    p_ver = sub.add_parser("verify", help="Verify manifest hashes and BOTH classical + PQ signatures")
    p_ver.add_argument("--bundle", type=Path, required=True)
    p_ver.add_argument("--ed25519-pub", type=Path, required=True)
    p_ver.add_argument("--pq-pub", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "keygen":
        paths = generate_hybrid_keypair(args.out, pq_alg=args.pq_alg)
        print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
        return 0
    if args.cmd == "package":
        bench = json.loads(args.benchmark_json.read_text(encoding="utf-8")) if args.benchmark_json else None
        build_agentskills_bundle(
            skill_dir=args.skill,
            out_dir=args.out,
            cases_dir=args.cases,
            benchmark=bench,
            version=args.version,
        )
        sig_path = sign_bundle(
            args.out,
            ed25519_key=args.ed25519_key,
            pq_key=args.pq_key,
            pq_alg=args.pq_alg,
            signer_id=args.signer_id,
        )
        print(json.dumps({"bundle": str(args.out), "signature": str(sig_path)}, indent=2))
        return 0
    if args.cmd == "verify":
        res = verify_bundle(args.bundle, ed25519_pub=args.ed25519_pub, pq_pub=args.pq_pub)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
