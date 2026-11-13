"""Checks that the material an environment is built from is usable and whole on this machine.

    python source.py --material DIR --report FILE

DIR is a Skill folder (one that holds SKILL.md) or a repository folder. The factory
refuses, before copying anything, a folder holding a file whose name says it keeps a
secret (`UpliftFactory.Factory.Job.Material`). This check reads the copy and finds:

- `empty`: a Skill whose SKILL.md says nothing, or a repository with no files;
- `outside`: a symbolic link that leads out of the folder, so part of the material is
  not in it;
- `submodule`: a `.gitmodules` file, so part of the repository lives in other
  repositories, fetched over the network;
- `large_file`: a Git Large File Storage pointer in place of a file, so the file's
  content is on a server, fetched over the network.

Writes FILE: the material's kind (`skill` or `repository`), its number of files,
whether it is usable (no findings) and each finding with the paths it names, relative
to DIR. Reads nothing but DIR and needs no network.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

LFS = b"version https://git-lfs.github.com/spec/v1"


def finding(check: str, paths: list[str], message: str) -> dict[str, Any]:
    return {"check": check, "paths": paths, "message": message}


def files(material: Path) -> list[Path]:
    found = []
    for folder, folders, names in os.walk(material):
        folders[:] = [name for name in folders if name != ".git"]
        found += [Path(folder) / name for name in names]
    return sorted(found)


def relative(material: Path, found: list[Path]) -> list[str]:
    return [str(path.relative_to(material)) for path in found]


def outside(material: Path, path: Path) -> bool:
    return path.is_symlink() and not path.resolve().is_relative_to(material.resolve())


def large_file(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as file:
        return file.read(len(LFS)) == LFS


def findings(material: Path) -> tuple[str, int, list[dict[str, Any]]]:
    kind = "skill" if (material / "SKILL.md").is_file() else "repository"
    paths = files(material)
    found = []

    if kind == "skill" and not (material / "SKILL.md").read_text(errors="replace").strip():
        found.append(finding("empty", ["SKILL.md"], "SKILL.md says nothing"))
    if not paths:
        found.append(finding("empty", [], "The folder holds no files"))

    links = [path for path in paths if outside(material, path)]
    if links:
        found.append(finding("outside", relative(material, links), "A link leads out of the folder"))

    if (material / ".gitmodules").is_file():
        found.append(
            finding("submodule", [".gitmodules"], "Part of the repository is in other repositories")
        )

    pointers = [path for path in paths if large_file(path)]
    if pointers:
        found.append(
            finding("large_file", relative(material, pointers), "A file's content is on a large-file server")
        )
    return kind, len(paths), found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--material", type=Path, required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    kind, count, found = findings(args.material)
    report = {"kind": kind, "files": count, "usable": not found, "findings": found}
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
