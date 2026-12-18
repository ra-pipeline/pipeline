#!/usr/bin/env python3
"""Mirror branches and tags from Open Bitbucket @ NRAO to GitHub."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_BITBUCKET_URL = "https://open-bitbucket.nrao.edu/scm/pipe/pipeline.git"
DEFAULT_GH_REPO = "ra-pipeline/pipeline"
FETCH_CONFIG = [
    "-c",
    "http.lowSpeedLimit=1000",
    "-c",
    "http.lowSpeedTime=30",
    "-c",
    "http.postBuffer=524288000",
]


def run_git(
    repo_dir: Path | None,
    args: list[str],
    *,
    check: bool = True,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a git command, optionally rooted in ``repo_dir``."""
    cmd = ["git"]
    if repo_dir is not None:
        cmd.extend(["-C", str(repo_dir)])
    cmd.extend(args)
    return subprocess.run(cmd, check=check, text=True, capture_output=capture)


def fetch_with_retry(
    repo_dir: Path,
    remote_url: str,
    refspecs: list[str],
    *,
    attempts: int = 4,
    initial_delay: int = 5,
) -> bool:
    """Fetch refspecs from ``remote_url`` with exponential backoff."""
    delay = initial_delay
    for attempt in range(1, attempts + 1):
        res = run_git(
            repo_dir,
            [*FETCH_CONFIG, "fetch", "--quiet", "--no-tags", "--", remote_url, *refspecs],
            check=False,
        )
        if res.returncode == 0:
            return True
        if attempt < attempts:
            print(f"Fetch failed (attempt {attempt}/{attempts}). Retrying in {delay}s...", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
    return False


def push_with_retry(
    repo_dir: Path,
    remote_url: str,
    refspecs: list[str],
    *,
    dry_run: bool = False,
    prune: bool = False,
    attempts: int = 3,
    initial_delay: int = 3,
) -> None:
    """Push refspecs atomically to ``remote_url`` with exponential backoff."""
    if not refspecs:
        print("No ref updates to push.")
        return

    push_args = ["push", "--atomic", "--porcelain"]
    if prune:
        push_args.append("--prune")
    if dry_run:
        push_args.append("--dry-run")
    push_args.extend(["--", remote_url, *refspecs])

    delay = initial_delay
    for attempt in range(1, attempts + 1):
        res = run_git(repo_dir, push_args, check=False)
        if res.returncode == 0:
            return
        if attempt == attempts:
            print(f"::error::Failed to push to {remote_url} after {attempts} attempts.", file=sys.stderr)
            sys.exit(1)
        print(f"Push failed (attempt {attempt}/{attempts}). Retrying in {delay}s...", file=sys.stderr)
        time.sleep(delay)
        delay *= 2


def list_refs(repo_dir: Path, prefix: str = "refs/") -> dict[str, str]:
    """Return ``{refname: sha}`` for refs under ``prefix`` in ``repo_dir``."""
    res = run_git(repo_dir, ["for-each-ref", "--format=%(refname) %(objectname)", prefix], capture=True)
    refs: dict[str, str] = {}
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        refname, sha = line.split(" ", 1)
        refs[refname] = sha
    return refs


def is_ancestor(repo_dir: Path, ancestor: str, descendant: str) -> bool:
    """Return True if ``ancestor`` is an ancestor commit of ``descendant``."""
    res = run_git(repo_dir, ["merge-base", "--is-ancestor", ancestor, descendant], check=False)
    return res.returncode == 0


def build_safe_refspecs(
    mirror_dir: Path,
    bb_refs: dict[str, str],
    gh_refs: dict[str, str],
) -> list[str]:
    """Compute non-destructive push refspecs preserving GitHub-only branches and commits."""
    refspecs: list[str] = []

    for refname, bb_sha in sorted(bb_refs.items()):
        gh_sha = gh_refs.get(refname)
        if gh_sha is None:
            refspecs.append(f"{bb_sha}:{refname}")
            continue
        if gh_sha == bb_sha:
            continue
        if refname.startswith("refs/tags/"):
            print(
                f"::warning::Skipping diverged tag {refname} (GitHub={gh_sha[:8]}, Bitbucket={bb_sha[:8]}).",
                file=sys.stderr,
            )
            continue
        if is_ancestor(mirror_dir, gh_sha, bb_sha):
            refspecs.append(f"{bb_sha}:{refname}")
        else:
            # Stateless fast-forward mode skips rebased Bitbucket branches too;
            # sync one individually with: sync_bitbucket_refs.py --branch <name> --setup-gh-auth
            print(
                f"::warning::Skipping non-fast-forward branch {refname} "
                f"(GitHub={gh_sha[:8]}, Bitbucket={bb_sha[:8]}).",
                file=sys.stderr,
            )

    return refspecs


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Mirror Bitbucket branches and tags to GitHub.")
    parser.add_argument("--bitbucket-url", default=os.environ.get("BITBUCKET_URL", DEFAULT_BITBUCKET_URL))
    parser.add_argument(
        "--github-repo",
        default=os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY", DEFAULT_GH_REPO),
    )
    parser.add_argument("--github-url", default=None, help="Explicit target Git URL (overrides --github-repo).")
    parser.add_argument(
        "--branch",
        action="append",
        default=[],
        help="Specific branch to sync (repeatable). If omitted, syncs all branches and tags.",
    )
    parser.add_argument("--prune", action="store_true", help="Prune deleted Bitbucket refs from GitHub.")
    parser.add_argument(
        "--preserve-github-only",
        action="store_true",
        help="Fast-forward only: never delete GitHub refs or overwrite diverged/ahead GitHub commits.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview git push without modifying GitHub.")
    parser.add_argument("--verify-main", action="store_true", help="Require refs/heads/main after fetching.")
    parser.add_argument("--setup-gh-auth", action="store_true", help="Run `gh auth setup-git` before pushing.")
    parser.add_argument(
        "--skip-if-unreachable",
        action="store_true",
        help="Exit 0 with a warning if Bitbucket cannot be reached.",
    )
    return parser.parse_args()


def main() -> int:
    """Run the Bitbucket-to-GitHub ref sync."""
    args = parse_args()
    gh_server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    github_url = args.github_url or f"{gh_server}/{args.github_repo}.git"

    for label, url in [("Bitbucket URL", args.bitbucket_url), ("GitHub URL", github_url)]:
        if not url.startswith("https://"):
            print(f"::error::{label} must use https:// (got {url}).", file=sys.stderr)
            return 1

    for branch in args.branch:
        if not branch or branch.startswith("-") or ".." in branch or ":" in branch:
            print(f"::error::Invalid branch name: {branch!r}", file=sys.stderr)
            return 1

    if args.setup_gh_auth:
        subprocess.run(["gh", "auth", "setup-git"], check=True)

    if args.branch:
        bb_fetch_specs = [f"+refs/heads/{b}:refs/heads/{b}" for b in args.branch]
        gh_fetch_specs = [f"+refs/heads/{b}:refs/remotes/gh/heads/{b}" for b in args.branch]
    else:
        bb_fetch_specs = ["+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"]
        gh_fetch_specs = ["+refs/heads/*:refs/remotes/gh/heads/*", "+refs/tags/*:refs/remotes/gh/tags/*"]

    with tempfile.TemporaryDirectory(prefix="bitbucket-mirror.") as tmp_dir:
        mirror_dir = Path(tmp_dir)
        run_git(mirror_dir, ["init", "--bare", "--quiet"])

        if not fetch_with_retry(mirror_dir, args.bitbucket_url, bb_fetch_specs):
            if args.skip_if_unreachable:
                print(f"::warning::{args.bitbucket_url} appears offline or unreachable. Skipping sync.")
                return 0
            print(f"::error::Failed to fetch from {args.bitbucket_url} after 4 attempts.", file=sys.stderr)
            return 1

        if args.verify_main:
            run_git(mirror_dir, ["show-ref", "--verify", "refs/heads/main"])

        if not args.preserve_github_only:
            push_with_retry(
                mirror_dir,
                github_url,
                bb_fetch_specs,
                dry_run=args.dry_run,
                prune=args.prune,
            )
            return 0

        if not fetch_with_retry(mirror_dir, github_url, gh_fetch_specs, attempts=3, initial_delay=3):
            print(f"::error::Failed to fetch current refs from {github_url}.", file=sys.stderr)
            return 1

        bb_refs = {
            k: v
            for k, v in list_refs(mirror_dir, "refs/").items()
            if k.startswith("refs/heads/") or k.startswith("refs/tags/")
        }
        raw_gh_refs = list_refs(mirror_dir, "refs/remotes/gh/")
        gh_refs = {f"refs/{k.removeprefix('refs/remotes/gh/')}": v for k, v in raw_gh_refs.items()}

        refspecs = build_safe_refspecs(mirror_dir, bb_refs, gh_refs)
        push_with_retry(mirror_dir, github_url, refspecs, dry_run=args.dry_run, prune=False)

    return 0


if __name__ == "__main__":
    sys.exit(main())
