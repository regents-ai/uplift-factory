"""Shows which supplied tasks are sound, with Harbor's own trials, oracle and no-op agents.

    python soundness.py --tasks DIR --sound-bar BAR --report FILE

DIR holds one folder per task in Harbor's format, as the task check
(`tasks.py`) accepted them. Each task is run twice with Harbor's trial runner, each time
in a fresh container with no network (`no_network_docker.NoNetworkDockerEnvironment`):
once with Harbor's `oracle` agent, which runs the task's known-good solution
(`solution/solve.sh`), and once with Harbor's `nop` agent, which does nothing. Each time
the task's own check (`tests/test.sh`) gives the reward. A task is sound when its
known-good solution reaches BAR (0 to 1) and doing nothing does not; any other task is
dropped, with the reason.

Harbor builds every trial before any runs, and refuses a task whose environment, agent or
check asks for a network, or whose container is not an image already on this machine
named by digest. Then nothing runs: FILE lists each refused task with the reason.

Writes FILE: Harbor's and Docker's versions, the sound bar, any refused tasks, each task's
image, both rewards, whether it is sound and why not, and every container Docker started,
with its network mode as Docker reported it while the container ran. Each trial's own
files (Harbor's result, the agents' and the check's logs) are under `trials/`. When
Docker started anything but one container with no network for each trial, or left one,
it says which on its last line and exits with status 1, writing no FILE.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from harbor.models.trial.config import AgentConfig
from harbor.models.trial.result import TrialResult

from autofa_preflight import screen_harbor_dir, sha256_report
from no_network_docker import Refused
from reward_probes import audit_harbor_verifier_static
from trials import Broken, Containers, failure, reward, run, started, task_files, trial, versions

TRIALS = Path("trials")


def verdict(name: str, oracle: TrialResult, nop: TrialResult, bar: float) -> dict[str, Any]:
    known_good, nothing = reward(oracle), reward(nop)
    if known_good is None:
        reason = f"its known-good solution was not scored: {failure(oracle)}"
    elif known_good < bar:
        reason = f"its known-good solution scored {known_good:g}, below the sound bar of {bar:g}"
    elif nothing is None:
        reason = f"doing nothing was not scored: {failure(nop)}"
    elif nothing >= bar:
        reason = f"doing nothing scored {nothing:g}, which reaches the sound bar of {bar:g}"
    else:
        reason = None
    return {"task": name, "oracle": known_good, "nop": nothing, "sound": reason is None, "reason": reason}


async def soundness(tasks: Path, bar: float, *, concurrency: int = 4) -> dict[str, Any]:
    folders = sorted(path for path in tasks.iterdir() if path.is_dir())
    report: dict[str, Any] = {**versions(), "sound_bar": bar}

    planned, refused = [], []
    verifier_audits: dict[str, dict[str, Any]] = {}
    for folder in folders:
        static_audit = audit_harbor_verifier_static(folder)
        verifier_audits[folder.name] = static_audit
        try:
            hashes = task_files(folder)
            planned.append(
                (
                    folder.name,
                    await trial(folder, AgentConfig(name="oracle"), f"{folder.name}__oracle", TRIALS),
                    await trial(folder, AgentConfig(name="nop"), f"{folder.name}__nop", TRIALS),
                    hashes,
                )
            )
        except Refused as refusal:
            refused.append({"task": folder.name, "reason": str(refusal)})
    if refused:
        empty_autofa = {
            "clean": True,
            "flagged_count": 0,
            "rollouts_checked": 0,
            "contaminated_pass_count": 0,
            "digest": sha256_report({"rollouts_checked": 0, "flagged_count": 0, "clean": True}),
        }
        return {
            **report,
            "refused": refused,
            "tasks": [],
            "containers": None,
            "verifier_audit": {
                "hardened": all(a["hardened"] for a in verifier_audits.values()),
                "tasks": verifier_audits,
            },
            "autofa": empty_autofa,
        }

    sem = asyncio.Semaphore(max(1, concurrency))

    async def run_trial(t):
        async with sem:
            return await t.run()

    async with Containers() as containers:
        async def run_pair(name, oracle, nop, hashes):
            oracle_res, nop_res = await asyncio.gather(run_trial(oracle), run_trial(nop))
            return (name, oracle_res, nop_res, oracle.task, hashes)

        results = list(await asyncio.gather(*(run_pair(*item) for item in planned)))
    report["containers"] = containers.check(trials=2 * len(planned))

    for name, oracle, nop, _task, hashes in results:
        if task_files(tasks / name) != hashes:
            raise Broken(f"task {name} changed during the soundness check")
        started(oracle)
        started(nop)
    report["refused"] = []
    report["tasks"] = [
        {
            **verdict(name, oracle, nop, bar),
            "image": task.config.environment.docker_image,
            "file_hashes": hashes,
            "verifier_audit": verifier_audits.get(name),
        }
        for name, oracle, nop, task, hashes in results
    ]
    report["verifier_audit"] = {
        "hardened": all(a["hardened"] for a in verifier_audits.values()),
        "tasks": verifier_audits,
    }
    # Run AutoFA deterministic cheating preflight on non-oracle trials (e.g. nop)
    # so any reward-file tampering or skip injection is surfaced in the soundness report.
    autofa_report = screen_harbor_dir(
        TRIALS,
        exclude_agents={"oracle"},
        pass_threshold=bar,
    )
    report["cheating_preflight"] = autofa_report
    report["autofa"] = {
        "schema": autofa_report["schema"],
        "clean": autofa_report["clean"],
        "flagged_count": autofa_report["flagged_count"],
        "rollouts_checked": autofa_report["rollouts_checked"],
        "contaminated_pass_count": autofa_report["contaminated_pass_count"],
        "digest": sha256_report(autofa_report),
    }
    return report


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--sound-bar", type=float, required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()

    report = await soundness(args.tasks, args.sound_bar, concurrency=args.concurrency)
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))
