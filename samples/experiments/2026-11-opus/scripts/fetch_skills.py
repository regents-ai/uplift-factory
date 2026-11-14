"""Downloads the three public Skill folders, pinned to a commit, into SLUG/skill/.

    uv run --no-project python /tmp/tt-experiment-1114/scripts/fetch_skills.py

Public GitHub files only, by plain GET; nothing is sent but the public paths. Writes
/tmp/tt-experiment-1114/sources/provenance.json with each Skill's repository, path,
commit, commit date and every file's sha256.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path("/tmp/tt-experiment-1114")
SKILLS = {
    "gitmoji": ("github/awesome-copilot", "skills/gitmoji"),
    "dependabot": ("github/awesome-copilot", "skills/dependabot"),
    "vercel-react-best-practices": ("vercel-labs/agent-skills", "skills/react-best-practices"),
}
HEADERS = {"User-Agent": "skill-fetch", "Accept": "application/vnd.github+json"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as response:
        return response.read()


def main() -> None:
    provenance = {}
    for slug, (repo, path) in SKILLS.items():
        [commit] = json.loads(get(f"https://api.github.com/repos/{repo}/commits?path={path}&per_page=1"))
        sha = commit["sha"]
        tree = json.loads(get(f"https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1"))
        assert not tree.get("truncated"), f"{repo} tree truncated"
        files = sorted(e["path"] for e in tree["tree"] if e["type"] == "blob" and e["path"].startswith(path + "/"))
        target = ROOT / slug / "skill"
        digests = {}
        for name in files:
            data = get(f"https://raw.githubusercontent.com/{repo}/{sha}/{name}")
            rel = name.removeprefix(path + "/")
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_bytes(data)
            digests[rel] = hashlib.sha256(data).hexdigest()
        provenance[slug] = {
            "repository": f"https://github.com/{repo}",
            "path": path,
            "commit": sha,
            "commit_date": commit["commit"]["committer"]["date"],
            "files": digests,
        }
        print(f"{slug}: {len(files)} files at {repo}@{sha[:12]} ({commit['commit']['committer']['date']})")
    (ROOT / "sources" / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
