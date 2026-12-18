#!/usr/bin/env python3
"""Reconcile an Open Bitbucket @ NRAO pull request event onto GitHub."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Any

DEFAULT_GH_REPO = "ra-pipeline/pipeline"


def gh(*args: str) -> str:
    """Execute a ``gh`` CLI command and return stdout."""
    return subprocess.check_output(["gh", *args], text=True, stderr=subprocess.PIPE)


def list_open_gh_prs(repo: str) -> list[dict[str, Any]]:
    """Return open pull requests on ``repo``."""
    return json.loads(
        gh(
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            "200",
            "--json",
            "number,title,headRefName,baseRefName,isDraft,body",
        )
    )


def upsert_mirror_pr(
    repo: str,
    pr_id: str,
    head: str,
    base: str,
    raw_title: str,
    is_draft: bool,
    existing: dict[str, Any] | None,
    *,
    dry_run: bool = False,
) -> None:
    """Create or update a mirrored GitHub PR for Bitbucket PR ``pr_id``."""
    title = f"[BB #{pr_id}] {raw_title}"
    marker = f"<!-- bb-pr:{pr_id} -->"

    if existing is None:
        bb_url = f"https://open-bitbucket.nrao.edu/projects/PIPE/repos/pipeline/pull-requests/{pr_id}"
        body = f"{marker}\nMirrored from Open Bitbucket @ NRAO: {bb_url}"
        cmd = ["pr", "create", "--repo", repo, "--head", head, "--base", base, "--title", title, "--body", body]
        if is_draft:
            cmd.append("--draft")
        print(f"Creating mirror PR for BB #{pr_id} ({head} -> {base})")
        if dry_run:
            return
        try:
            gh(*cmd)
        except subprocess.CalledProcessError as exc:
            if "No commits between" in exc.stderr:
                print(f"::notice::Skipping BB #{pr_id}: no commits between {base} and {head}.")
                return
            if "already exists" in exc.stderr:
                print(f"::notice::Skipping BB #{pr_id}: a GitHub PR already exists for {head} -> {base}.")
                return
            print(exc.stderr, file=sys.stderr)
            raise
        return

    num = str(existing["number"])
    if existing["title"] != title or existing["baseRefName"] != base:
        print(f"Updating mirror PR #{num} for BB #{pr_id}")
        if not dry_run:
            gh("pr", "edit", num, "--repo", repo, "--title", title, "--base", base)
    if existing["isDraft"] != is_draft:
        print(f"Updating draft={is_draft} on mirror PR #{num} for BB #{pr_id}")
        if not dry_run:
            if is_draft:
                gh("pr", "ready", "--undo", num, "--repo", repo)
            else:
                gh("pr", "ready", num, "--repo", repo)


def close_mirror_pr(repo: str, num: str, pr_id: str, reason: str, *, dry_run: bool = False) -> None:
    """Close a mirrored GitHub PR."""
    print(f"Closing mirror PR #{num} ({reason})")
    if not dry_run:
        gh("pr", "close", num, "--repo", repo, "--comment", f"Closed automatically ({reason} on Bitbucket PR #{pr_id}).")


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Reconcile a Bitbucket PR webhook event onto GitHub.")
    parser.add_argument(
        "--github-repo",
        default=os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY", DEFAULT_GH_REPO),
    )
    parser.add_argument("--event-key", required=True)
    parser.add_argument("--pr-id", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--draft", default="false")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    """Handle a single Bitbucket PR webhook event."""
    args = parse_args()
    open_prs = list_open_gh_prs(args.github_repo)
    marker_re = re.compile(rf"<!--\s*bb-pr:{re.escape(args.pr_id)}\s*-->")
    existing = next((p for p in open_prs if marker_re.search(p.get("body") or "")), None)

    if existing is None and args.event_key in ("pr:opened", "pr:modified"):
        non_mirror = next(
            (p for p in open_prs if p.get("headRefName") == args.head and p.get("baseRefName") == args.base),
            None,
        )
        if non_mirror is not None:
            print(
                f"::notice::Skipping BB #{args.pr_id}: GitHub-only PR #{non_mirror['number']} "
                f"already exists for {args.head} -> {args.base}."
            )
            return 0

    is_draft = args.draft.lower() == "true"
    if args.event_key in ("pr:opened", "pr:modified"):
        upsert_mirror_pr(
            args.github_repo,
            args.pr_id,
            args.head,
            args.base,
            args.title,
            is_draft,
            existing,
            dry_run=args.dry_run,
        )
    elif args.event_key in ("pr:declined", "pr:deleted", "pr:merged") and existing is not None:
        close_mirror_pr(args.github_repo, str(existing["number"]), args.pr_id, args.event_key, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
