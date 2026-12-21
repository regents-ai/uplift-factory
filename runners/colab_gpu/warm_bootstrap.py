"""Idempotent warm VM & wheelhouse bootstrapper for Google Colab (`uplift.colab_bootstrap.v1`).

Eliminates repeated 5-8 minute cold `git clone` / `pip install` / toolchain setup
across multi-arm tournaments and reused Colab VMs by:
  1. Hashing the requested profile + pinned packages + setup commands into a
     deterministic SHA-256 fingerprint.
  2. Short-circuiting in < 1 second when `/content/.uf_warm_cache/<fingerprint>.ready`
     is already present on a warm VM.
  3. Automatically leveraging a mounted Google Drive wheelhouse
     (`/content/drive/MyDrive/uf_wheelhouse`) and persistent cache directories
     (`PIP_CACHE_DIR`, `UV_CACHE_DIR`, `HF_HOME`, `CARGO_HOME`, `RUSTUP_HOME`)
     when present.
  4. Supporting both ML post-training stacks (`prime-rl`, `trl`, `peft`, `vllm`,
     `verifiers`) and Rust -> WebAssembly (`wasm32-unknown-unknown` + `wasmtime`)
     simulation toolchains.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = "uplift.colab_bootstrap.v1"
DEFAULT_CACHE_ROOT = "/content/.uf_warm_cache"
DEFAULT_DRIVE_WHEELHOUSE = "/content/drive/MyDrive/uf_wheelhouse"


@dataclass(frozen=True)
class BootstrapProfile:
    name: str
    pip_packages: tuple[str, ...]
    shell_setup: tuple[str, ...]
    verify_python: str


PROFILES: dict[str, BootstrapProfile] = {
    "python_minimal": BootstrapProfile(
        name="python_minimal",
        pip_packages=(),
        shell_setup=(),
        verify_python="import sys; versions['python'] = sys.version.split()[0]",
    ),
    "ml_posttrain_lite": BootstrapProfile(
        name="ml_posttrain_lite",
        pip_packages=(
            "uv",
            "transformers>=4.49",
            "trl>=0.16",
            "peft>=0.14",
            "datasets>=3.2",
            "accelerate",
            "huggingface_hub>=0.28",
        ),
        shell_setup=(),
        verify_python=(
            "import transformers, trl, peft; "
            "versions['transformers'] = transformers.__version__; "
            "versions['trl'] = trl.__version__; "
            "versions['peft'] = peft.__version__"
        ),
    ),
    "ml_posttrain": BootstrapProfile(
        name="ml_posttrain",
        pip_packages=(
            "uv",
            "transformers>=4.49",
            "trl>=0.16",
            "peft>=0.14",
            "datasets>=3.2",
            "accelerate",
            "bitsandbytes",
            "huggingface_hub>=0.28",
            "vllm",
            "verifiers",
        ),
        shell_setup=(),
        verify_python=(
            "import transformers, trl, peft; "
            "versions['transformers'] = transformers.__version__; "
            "versions['trl'] = trl.__version__; "
            "versions['peft'] = peft.__version__"
        ),
    ),
    "codebase_rl_g4": BootstrapProfile(
        name="codebase_rl_g4",
        pip_packages=(
            "uv",
            "transformers>=5.2.0",
            "trl>=0.16",
            "peft>=0.15",
            "accelerate",
            "safetensors",
            "bitsandbytes",
            "huggingface_hub>=0.28",
            "vllm",
        ),
        shell_setup=(),
        verify_python=(
            "import torch, transformers, peft, trl; "
            "versions['torch'] = torch.__version__; "
            "versions['transformers'] = transformers.__version__; "
            "versions['peft'] = peft.__version__; "
            "versions['trl'] = trl.__version__; "
            "versions['cuda'] = str(torch.cuda.is_available()); "
            "versions['gpu'] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none'"
        ),
    ),
    "rust_wasm_sim": BootstrapProfile(
        name="rust_wasm_sim",
        pip_packages=("wasmtime",),
        shell_setup=(
            # Install rustup + stable rustc + wasm32-unknown-unknown target idempotently.
            (
                'export PATH="$HOME/.cargo/bin:$PATH"; '
                'if ! command -v rustc >/dev/null 2>&1; then '
                'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable; '
                'fi; '
                'export PATH="$HOME/.cargo/bin:$PATH"; '
                'rustup target add wasm32-unknown-unknown'
            ),
        ),
        verify_python=(
            "import os, shutil, subprocess, wasmtime; "
            "cargo_bin = os.path.expanduser('~/.cargo/bin'); "
            "env = dict(os.environ); env['PATH'] = cargo_bin + ':' + env.get('PATH', ''); "
            "rustc = shutil.which('rustc', path=env['PATH']); "
            "assert rustc, 'rustc not found after rust_wasm_sim bootstrap'; "
            "versions['rustc'] = subprocess.check_output([rustc, '--version'], text=True, env=env).strip(); "
            "targets = subprocess.check_output(['rustup', 'target', 'list', '--installed'], text=True, env=env); "
            "assert 'wasm32-unknown-unknown' in targets, 'wasm32-unknown-unknown target missing'; "
            "versions['wasm_target'] = 'wasm32-unknown-unknown'; "
            "versions['wasmtime'] = getattr(wasmtime, '__version__', 'installed')"
        ),
    ),
    "cuda_hopper": BootstrapProfile(
        name="cuda_hopper",
        pip_packages=(),
        shell_setup=(),
        verify_python=(
            "import shutil, subprocess; "
            "nvcc = shutil.which('nvcc'); "
            "assert nvcc, 'nvcc not found after cuda_hopper bootstrap'; "
            "versions['nvcc'] = subprocess.check_output([nvcc, '--version'], text=True).splitlines()[-1].strip(); "
            "smi = shutil.which('nvidia-smi'); "
            "assert smi, 'nvidia-smi not found after cuda_hopper bootstrap'; "
            "q = subprocess.check_output([smi, '--query-gpu=name,compute_cap,memory.total,power.limit,clocks.max.sm,driver_version', '--format=csv,noheader'], text=True).strip(); "
            "versions['gpu_info'] = q; "
            "versions['ptxas'] = shutil.which('ptxas') or ''; "
            "versions['cuobjdump'] = shutil.which('cuobjdump') or ''"
        ),
    ),
    "rust_native": BootstrapProfile(
        name="rust_native",
        pip_packages=(),
        shell_setup=(
            (
                'export PATH="$HOME/.cargo/bin:$PATH"; '
                'if ! command -v rustc >/dev/null 2>&1; then '
                'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable; '
                'fi'
            ),
        ),
        verify_python=(
            "import os, shutil, subprocess; "
            "cargo_bin = os.path.expanduser('~/.cargo/bin'); "
            "env = dict(os.environ); env['PATH'] = cargo_bin + ':' + env.get('PATH', ''); "
            "rustc = shutil.which('rustc', path=env['PATH']); "
            "cargo = shutil.which('cargo', path=env['PATH']); "
            "assert rustc and cargo, 'rustc/cargo not found after rust_native bootstrap'; "
            "versions['rustc'] = subprocess.check_output([rustc, '--version'], text=True, env=env).strip(); "
            "versions['cargo'] = subprocess.check_output([cargo, '--version'], text=True, env=env).strip(); "
            "versions['nproc'] = str(os.cpu_count() or 1); "
            "versions['cc'] = shutil.which('gcc') or shutil.which('cc') or shutil.which('clang') or ''"
        ),
    ),
    "lean4_yukon": BootstrapProfile(
        name="lean4_yukon",
        pip_packages=(),
        shell_setup=(
            (
                'export PATH="$HOME/.elan/bin:$PATH"; '
                'if ! command -v elan >/dev/null 2>&1; then '
                'curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain none; '
                'fi'
            ),
        ),
        verify_python=(
            "import os, shutil, subprocess; "
            "elan_bin = os.path.expanduser('~/.elan/bin'); "
            "env = dict(os.environ); env['PATH'] = elan_bin + ':' + env.get('PATH', ''); "
            "elan = shutil.which('elan', path=env['PATH']); "
            "assert elan, 'elan not found after lean4_yukon bootstrap'; "
            "versions['elan'] = subprocess.check_output([elan, '--version'], text=True, env=env).strip(); "
            "versions['nproc'] = str(os.cpu_count() or 1)"
        ),
    ),
    "custom": BootstrapProfile(
        name="custom",
        pip_packages=(),
        shell_setup=(),
        verify_python="import sys; versions['python'] = sys.version.split()[0]",
    ),
}


def bootstrap_fingerprint(
    profile: str,
    *,
    extra_packages: tuple[str, ...] | list[str] = (),
    extra_commands: tuple[str, ...] | list[str] = (),
    cache_root: str = DEFAULT_CACHE_ROOT,
) -> str:
    """Compute a deterministic 16-hex fingerprint for the requested warm environment."""
    if profile not in PROFILES:
        raise ValueError(f"Unknown bootstrap profile {profile!r}; choose from {sorted(PROFILES)}")
    spec = PROFILES[profile]
    payload = {
        "schema": SCHEMA_VERSION,
        "profile": spec.name,
        "pip_packages": [*spec.pip_packages, *list(extra_packages)],
        "shell_setup": [*spec.shell_setup, *list(extra_commands)],
        "cache_root": cache_root,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return digest[:16]


def build_bootstrap_script(
    profile: str,
    *,
    extra_packages: tuple[str, ...] | list[str] = (),
    extra_commands: tuple[str, ...] | list[str] = (),
    cache_root: str = DEFAULT_CACHE_ROOT,
    drive_wheelhouse: str = DEFAULT_DRIVE_WHEELHOUSE,
    force_rebuild: bool = False,
) -> tuple[str, str]:
    """Return `(fingerprint, remote_python_script)` for idempotent Colab VM bootstrap."""
    if profile not in PROFILES:
        raise ValueError(f"Unknown bootstrap profile {profile!r}; choose from {sorted(PROFILES)}")
    spec = PROFILES[profile]
    fp = bootstrap_fingerprint(
        profile,
        extra_packages=extra_packages,
        extra_commands=extra_commands,
        cache_root=cache_root,
    )
    packages = [*spec.pip_packages, *list(extra_packages)]
    shell_cmds = [*spec.shell_setup, *list(extra_commands)]

    script = f"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

t0 = time.monotonic()
cache_root = Path({cache_root!r})
cache_root.mkdir(parents=True, exist_ok=True)
marker = cache_root / "{fp}.ready"
drive_wh = Path({drive_wheelhouse!r})

os.environ.setdefault("PIP_CACHE_DIR", str(cache_root / "pip"))
os.environ.setdefault("UV_CACHE_DIR", str(cache_root / "uv"))
os.environ.setdefault("HF_HOME", str(cache_root / "hf"))
cargo_bin = os.path.expanduser("~/.cargo/bin")
elan_bin = os.path.expanduser("~/.elan/bin")
cuda_bin = "/usr/local/cuda/bin"
for extra_bin in (cargo_bin, elan_bin, cuda_bin):
    if extra_bin not in os.environ.get("PATH", ""):
        os.environ["PATH"] = extra_bin + ":" + os.environ.get("PATH", "")

if marker.is_file() and not {bool(force_rebuild)!r}:
    cached = json.loads(marker.read_text(encoding="utf-8"))
    cached["cache_hit"] = True
    cached["elapsed_seconds"] = round(time.monotonic() - t0, 3)
    print("UF_BOOTSTRAP_RESULT:" + json.dumps(cached), flush=True)
else:
    packages = {packages!r}
    shell_cmds = {shell_cmds!r}
    wheelhouse_used = drive_wh.is_dir()

    for cmd in shell_cmds:
        proc = subprocess.run(["bash", "-lc", cmd], text=True, capture_output=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Warm bootstrap shell step failed (rc={{proc.returncode}}): {{proc.stderr[-1200:] or proc.stdout[-1200:]}}"
            )

    if packages:
        pip_cmd = [sys.executable, "-m", "pip", "install", "-q", "--cache-dir", str(cache_root / "pip")]
        if wheelhouse_used:
            pip_cmd.extend(["--find-links", str(drive_wh)])
        pip_cmd.extend(packages)
        proc = subprocess.run(pip_cmd, text=True, capture_output=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Warm bootstrap pip install failed (rc={{proc.returncode}}): {{proc.stderr[-1200:] or proc.stdout[-1200:]}}"
            )

    versions = {{"python": sys.version.split()[0]}}
    {spec.verify_python}

    result = {{
        "schema": {SCHEMA_VERSION!r},
        "profile": {spec.name!r},
        "fingerprint": {fp!r},
        "cache_hit": False,
        "wheelhouse_used": wheelhouse_used,
        "cache_root": str(cache_root),
        "versions": versions,
        "elapsed_seconds": round(time.monotonic() - t0, 3),
    }}
    marker.write_text(json.dumps(result, indent=2) + "\\n", encoding="utf-8")
    print("UF_BOOTSTRAP_RESULT:" + json.dumps(result), flush=True)
"""
    return fp, script.lstrip()


def parse_bootstrap_output(stdout: str) -> dict[str, Any]:
    """Extract structured bootstrap JSON payload from remote stdout."""
    for line in reversed(stdout.splitlines()):
        if line.startswith("UF_BOOTSTRAP_RESULT:"):
            return json.loads(line[len("UF_BOOTSTRAP_RESULT:") :])
    raise RuntimeError(f"Bootstrap script did not emit UF_BOOTSTRAP_RESULT marker; tail: {stdout[-400:]!r}")


def ensure_warm_environment(
    session: Any,
    profile: str = "ml_posttrain_lite",
    *,
    extra_packages: tuple[str, ...] | list[str] = (),
    extra_commands: tuple[str, ...] | list[str] = (),
    cache_root: str = DEFAULT_CACHE_ROOT,
    drive_wheelhouse: str = DEFAULT_DRIVE_WHEELHOUSE,
    force_rebuild: bool = False,
    exec_timeout: int = 420,
    subprocess_timeout: float = 480.0,
) -> dict[str, Any]:
    """Run idempotent warm bootstrap on a live `ColabSession` and return telemetry."""
    _fp, script = build_bootstrap_script(
        profile,
        extra_packages=extra_packages,
        extra_commands=extra_commands,
        cache_root=cache_root,
        drive_wheelhouse=drive_wheelhouse,
        force_rebuild=force_rebuild,
    )
    out = session.exec_python(
        script,
        echo=False,
        retries=3,
        exec_timeout=exec_timeout,
        subprocess_timeout=subprocess_timeout,
    )
    return parse_bootstrap_output(out)
