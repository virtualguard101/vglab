#!/usr/bin/env python3
"""Safely sync initialized submodules to their remote branch tips.

Replaces `git submodule update --remote --merge`: it only performs
fast-forwards and never creates machine-local merge commits inside a submodule.
If a submodule has local commits that are ahead of or diverged from its remote
branch, it refuses to move it and reports the problem.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("vglab.sync_submodules")


class GitError(RuntimeError):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = ["git", "-C", str(cwd), *args]
    logger.debug("+ %s", " ".join(cmd))
    result = subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        suffix = f": {detail}" if detail else ""
        raise GitError(f"git {' '.join(args)} failed (exit {result.returncode}){suffix}")
    return result


def is_ancestor(cwd: Path, ancestor: str, descendant: str) -> bool:
    result = git(cwd, "merge-base", "--is-ancestor", ancestor, descendant, check=False)
    if result.returncode not in (0, 1):
        raise GitError(
            f"cannot compare {ancestor} and {descendant}: "
            f"{(result.stderr or result.stdout).strip()}"
        )
    return result.returncode == 0


def load_submodules() -> list[dict[str, str]]:
    result = git(ROOT, "config", "--file", ".gitmodules", "--list", check=False)
    if result.returncode != 0:
        return []
    modules: dict[str, dict[str, str]] = {}
    pattern = re.compile(r"^submodule\.(?P<name>.+)\.(?P<prop>path|branch)$")
    for line in result.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        match = pattern.match(key)
        if match and match.group("prop") == "path":
            modules.setdefault(match.group("name"), {})["path"] = value
        elif match and match.group("prop") == "branch":
            modules.setdefault(match.group("name"), {})["branch"] = value
    return [mod for mod in modules.values() if mod.get("path")]


def detect_remote_branch(path: Path, configured: str | None) -> str:
    if configured and configured != ".":
        return configured

    head = git(
        path,
        "symbolic-ref",
        "--quiet",
        "--short",
        "refs/remotes/origin/HEAD",
        check=False,
    )
    if head.returncode == 0 and head.stdout.strip().startswith("origin/"):
        return head.stdout.strip().removeprefix("origin/")

    branch = git(path, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    if branch.returncode == 0:
        name = branch.stdout.strip()
        if git(path, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}", check=False).returncode == 0:
            return name

    raise GitError(
        "cannot determine the remote branch (no origin/HEAD or upstream branch)"
    )


def sync_submodule(module: dict[str, str]) -> bool:
    rel_path = module["path"]
    path = ROOT / rel_path
    if not (path / ".git").exists():
        logger.warning("Skipping %s: not initialized", rel_path)
        return False

    status = git(path, "status", "--porcelain").stdout.strip()
    if status:
        raise GitError(
            f"submodule {rel_path} has uncommitted changes; refusing to move it:\n{status}"
        )

    git(path, "fetch", "origin", "--prune")
    branch = detect_remote_branch(path, module.get("branch"))
    remote_ref = f"refs/remotes/origin/{branch}"
    if git(path, "rev-parse", "--verify", "--quiet", remote_ref, check=False).returncode != 0:
        raise GitError(f"remote branch origin/{branch} not found")

    target = git(path, "rev-parse", remote_ref).stdout.strip()
    current = git(path, "rev-parse", "HEAD").stdout.strip()
    if current == target:
        logger.info("%s: up to date (%s)", rel_path, current[:12])
        return False

    if not is_ancestor(path, current, target):
        if is_ancestor(path, target, current):
            reason = "is ahead of"
        else:
            reason = "has diverged from"
        raise GitError(
            f"submodule {rel_path} {reason} origin/{branch}; "
            "commit/push or reconcile it manually before syncing"
        )

    current_branch = git(path, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    if current_branch.returncode == 0:
        git(path, "merge", "--ff-only", remote_ref)
    else:
        git(path, "checkout", "--detach", target)
    logger.info("%s: fast-forwarded to %s", rel_path, target[:12])
    return True


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def main() -> int:
    configure_logging()
    modules = load_submodules()
    if not modules:
        logger.info("No submodules configured.")
        return 0

    failures = 0
    updated = 0
    for module in modules:
        try:
            if sync_submodule(module):
                updated += 1
        except GitError as exc:
            failures += 1
            logger.error("%s", exc)

    logger.info("Submodule sync done: %d updated, %d failed.", updated, failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
