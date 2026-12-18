#!/usr/bin/env python3
"""Generate a Mermaid ``gitGraph`` timeline from the repository's Git history.

Summarizes ``main`` and recent ``release/*`` branches—highlighting branch
points, CalVer release tags, intermediate commit counts, the most recent
feature-branch merge into ``main``, and the most recent cherry-pick between
``main`` and a release branch—into a Markdown file suitable for Sphinx
documentation via MyST ``{include}``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
import logging
from pathlib import Path
import re
import subprocess
import sys

LOG = logging.getLogger(__name__)

CALVER_TAG_RE = re.compile(r'^(\d{4})\.(\d+)\.(\d+)\.(\d+)$')
PR_NUM_RE = re.compile(r'Pull request #(\d+)')


@dataclass
class CommitInfo:
    """Metadata for a single Git commit selected for the timeline."""

    sha: str
    short_sha: str
    timestamp: int
    subject: str
    branch: str
    tags: list[str] = field(default_factory=list)
    cherry_pick_of: str | None = None
    merge_from: str | None = None
    highlight: bool = False
    spacer_label: str | None = None


def _run_git(repo: Path, *args: str, check: bool = True) -> str:
    """Run a git command in ``repo`` and return stripped stdout."""
    proc = subprocess.run(
        ['git', '-C', str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f'git {" ".join(args)} failed: {proc.stderr.strip()}')
    return proc.stdout.strip()


def _parse_calver(tag: str) -> tuple[int, ...] | None:
    """Return a sortable integer tuple for ``YYYY.M.m.p`` tags, else ``None``."""
    match = CALVER_TAG_RE.match(tag)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def _pick_primary_tag(tags: list[str]) -> str | None:
    """Pick a single representative tag to avoid vertical label stacking."""
    if not tags:
        return None
    boundary_tags = [t for t in tags if t.endswith('.0')]
    return boundary_tags[-1] if boundary_tags else tags[-1]


def _resolve_main_ref(repo: Path) -> str:
    """Resolve the mainline branch reference available in the local clone."""
    for candidate in ('main', 'origin/main', 'gh/main', 'HEAD'):
        if _run_git(repo, 'rev-parse', '--verify', '--quiet', candidate, check=False):
            return candidate
    raise RuntimeError('Could not resolve a mainline ref (main, origin/main, or HEAD).')


def _resolve_main_fork_commit(repo: Path, main_ref: str, rb_ref: str, fp_main_shas: set[str]) -> str:
    """Return the first-parent commit on ``main_ref`` where ``rb_ref`` diverged."""
    mb = _run_git(repo, 'merge-base', main_ref, rb_ref)
    if mb in fp_main_shas:
        return mb
    desc = _run_git(repo, 'log', '--first-parent', '--reverse', '--format=%H', f'{mb}..{main_ref}', check=False)
    if desc:
        return desc.splitlines()[0].strip()
    return mb


def _discover_release_branches(repo: Path, max_releases: int) -> list[tuple[str, str]]:
    """Return up to ``max_releases`` ``(display_name, git_ref)`` pairs sorted oldest-first."""
    raw = _run_git(
        repo,
        'for-each-ref',
        '--format=%(refname:short)',
        'refs/heads/release/',
        'refs/remotes/',
        check=False,
    )
    candidates: dict[str, str] = {}
    for ref in raw.splitlines():
        ref = ref.strip()
        if not ref or ref.endswith('/HEAD'):
            continue
        if ref.startswith('release/'):
            short = ref
        elif '/release/' in ref:
            short = 'release/' + ref.split('/release/', 1)[1]
        else:
            continue
        if short not in candidates or ref == short or ref.startswith('origin/'):
            candidates[short] = ref

    def sort_key(item: tuple[str, str]) -> tuple[int, ...]:
        ver_str = item[0].removeprefix('release/')
        parts = [int(p) for p in re.findall(r'\d+', ver_str)]
        return tuple(parts) if parts else (0,)

    sorted_branches = sorted(candidates.items(), key=sort_key)
    if max_releases > 0:
        sorted_branches = sorted_branches[-max_releases:]
    return sorted_branches


def _load_tag_map(repo: Path) -> dict[str, list[str]]:
    """Map full commit SHAs to sorted CalVer tags."""
    raw = _run_git(
        repo,
        'for-each-ref',
        '--format=%(*objectname) %(objectname) %(refname:short)',
        'refs/tags',
        check=False,
    )
    tag_map: dict[str, list[str]] = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) == 2:
            obj_sha, tag = parts
            target_sha = obj_sha
        elif len(parts) == 3:
            peeled_sha, obj_sha, tag = parts
            target_sha = peeled_sha or obj_sha
        else:
            continue
        if _parse_calver(tag) is None:
            continue
        tag_map.setdefault(target_sha, []).append(tag)

    for tags in tag_map.values():
        tags.sort(key=lambda t: _parse_calver(t) or ())
    return tag_map


def _get_branch_commits(
    repo: Path,
    rev_range: str,
    branch_name: str,
    tag_map: dict[str, list[str]],
    *,
    first_parent: bool = True,
) -> list[CommitInfo]:
    """Return commits in ``rev_range`` in chronological (oldest-first) order."""
    args = ['log', '--reverse', '--format=%H%x1f%h%x1f%ct%x1f%s%x1e']
    if first_parent:
        args.append('--first-parent')
    args.append(rev_range)
    raw = _run_git(repo, *args, check=False)
    commits: list[CommitInfo] = []
    for record in raw.split('\x1e'):
        record = record.strip('\n')
        if not record:
            continue
        fields = record.split('\x1f')
        if len(fields) < 4:
            continue
        sha, short_sha, ct_str, subject = fields[:4]
        commits.append(
            CommitInfo(
                sha=sha,
                short_sha=short_sha,
                timestamp=int(ct_str),
                subject=subject.strip(),
                branch=branch_name,
                tags=list(tag_map.get(sha, [])),
            )
        )
    return commits


def _map_to_first_parent(repo: Path, sha: str, branch_ref: str, fp_shas: set[str]) -> str | None:
    """Map ``sha`` to the ``--first-parent`` commit on ``branch_ref`` that contains it."""
    if sha in fp_shas:
        return sha
    desc = _run_git(repo, 'log', '--first-parent', '--reverse', '--format=%H', f'{sha}..{branch_ref}', check=False)
    if desc:
        return desc.splitlines()[0].strip()
    return None


def _find_latest_cherry_pick(
    repo: Path,
    main_ref: str,
    release_branches: list[tuple[str, str]],
    merge_bases: dict[str, str],
    fp_main_shas: set[str],
) -> tuple[str, str, str] | None:
    """Find the most recent patch-equivalent cherry-pick ``(main_fp_sha, rel_branch, rel_fp_sha)``.

    Uses ``git cherry`` + ``git patch-id --stable`` so backports without ``-x``
    markers are still detected.
    """
    best: tuple[int, str, str, str] | None = None
    for display_name, ref in release_branches:
        out = _run_git(repo, 'cherry', main_ref, ref, check=False)
        equiv_shas = [line[2:].strip() for line in out.splitlines() if line.startswith('- ')]
        if not equiv_shas:
            continue
        rel_sha = equiv_shas[-1]
        fp_rel_shas = set(
            _run_git(repo, 'rev-list', '--first-parent', f'{merge_bases[display_name]}..{ref}').splitlines()
        )
        rel_fp_sha = _map_to_first_parent(repo, rel_sha, ref, fp_rel_shas)
        if not rel_fp_sha:
            continue
        rel_ts = int(_run_git(repo, 'log', '-1', '--format=%ct', rel_fp_sha))
        if best is not None and rel_ts <= best[0]:
            continue

        # Compute patch-id of the release commit and match it against main commits since merge-base.
        diff_proc = subprocess.run(
            ['git', '-C', str(repo), 'diff-tree', '-p', rel_sha],
            capture_output=True,
            text=True,
            check=False,
        )
        pid_proc = subprocess.run(
            ['git', '-C', str(repo), 'patch-id', '--stable'],
            input=diff_proc.stdout,
            capture_output=True,
            text=True,
            check=False,
        )
        if not pid_proc.stdout.strip():
            continue
        target_pid = pid_proc.stdout.split()[0]

        mb = merge_bases[display_name]
        main_diffs = subprocess.Popen(
            ['git', '-C', str(repo), 'log', '--no-merges', '-p', '-n', '500', f'{mb}..{main_ref}'],
            stdout=subprocess.PIPE,
            text=True,
        )
        main_pids = subprocess.run(
            ['git', '-C', str(repo), 'patch-id', '--stable'],
            stdin=main_diffs.stdout,
            capture_output=True,
            text=True,
            check=False,
        )
        if main_diffs.stdout:
            main_diffs.stdout.close()
        main_diffs.wait()

        matched_main_sha: str | None = None
        for line in main_pids.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == target_pid:
                matched_main_sha = parts[1]
                break
        if not matched_main_sha:
            continue

        matched_main_fp = _map_to_first_parent(repo, matched_main_sha, main_ref, fp_main_shas)
        if not matched_main_fp:
            continue

        best = (rel_ts, matched_main_fp, display_name, rel_fp_sha)

    if best is None:
        return None
    return best[1], best[2], best[3]


def _find_latest_merge(
    repo: Path,
    main_ref: str,
    tag_map: dict[str, list[str]],
) -> tuple[str, str, str, list[CommitInfo]] | None:
    """Return ``(merge_sha, parent1_sha, feature_branch_name, feature_commits)`` for the latest PR merge."""
    raw = _run_git(
        repo, 'log', '--merges', '--first-parent', '-n', '1', '--format=%H%x1f%P%x1f%s', main_ref, check=False
    )
    if not raw or '\x1f' not in raw:
        return None
    merge_sha, parents_str, subject = raw.split('\x1f', 2)
    parents = parents_str.split()
    if len(parents) < 2:
        return None
    p1, p2 = parents[0], parents[1]

    pr_match = PR_NUM_RE.search(subject)
    feature_branch = f'pr/{pr_match.group(1)}' if pr_match else 'feature'
    f_commits = _get_branch_commits(repo, f'{p1}..{p2}', feature_branch, tag_map, first_parent=False)
    if not f_commits:
        return None
    # Keep at most 2 representative commits (first + last) on the feature branch.
    if len(f_commits) > 2:
        f_commits = [f_commits[0], f_commits[-1]]
    return merge_sha, p1, feature_branch, f_commits


def _select_milestones_with_spacers(
    commits: list[CommitInfo],
    *,
    required_shas: set[str],
    max_milestones: int,
) -> list[CommitInfo]:
    """Select key milestones and insert untagged spacer commits to prevent tag overlap."""
    if not commits:
        return []

    selected_indices: set[int] = set()
    tagged_indices = [i for i, c in enumerate(commits) if c.tags]

    selected_indices.add(0)
    selected_indices.add(len(commits) - 1)
    for i, c in enumerate(commits):
        if c.sha in required_shas:
            selected_indices.add(i)

    if tagged_indices:
        selected_indices.add(tagged_indices[0])
        selected_indices.add(tagged_indices[-1])
        commits[tagged_indices[-1]].highlight = True

        budget = max(0, max_milestones - len(selected_indices))
        if budget > 0 and len(tagged_indices) > 2:
            step = max(2, len(tagged_indices) // (budget + 1))
            for idx in tagged_indices[step:-1:step]:
                if len(selected_indices) >= max_milestones:
                    break
                selected_indices.add(idx)

    ordered_idx = sorted(selected_indices)
    result: list[CommitInfo] = []

    for pos, idx in enumerate(ordered_idx):
        curr = commits[idx]
        if pos > 0:
            prev_idx = ordered_idx[pos - 1]
            prev = commits[prev_idx]
            gap = idx - prev_idx - 1
            both_tagged = bool(_pick_primary_tag(prev.tags) and _pick_primary_tag(curr.tags))
            if gap > 0 and (both_tagged or gap >= 5):
                mid_idx = (prev_idx + idx) // 2
                mid = commits[mid_idx]
                spacer = CommitInfo(
                    sha=mid.sha if mid_idx not in selected_indices else f'{mid.sha}-gap-{idx}',
                    short_sha=mid.short_sha,
                    timestamp=mid.timestamp,
                    subject='',
                    branch=curr.branch,
                    tags=[],
                    spacer_label=f'+{gap} commits ({mid.short_sha[:7]})',
                )
                result.append(spacer)
        result.append(curr)

    return result


def _quote_branch(name: str) -> str:
    """Quote a Mermaid gitGraph branch name when it contains special chars."""
    if name == 'main':
        return 'main'
    return f'"{name}"'


def generate_git_timeline(
    repo: Path,
    *,
    max_releases: int = 3,
    max_commits_per_branch: int = 5,
) -> str:
    """Build a Markdown string containing a Mermaid ``gitGraph`` from ``repo``."""
    main_ref = _resolve_main_ref(repo)
    tag_map = _load_tag_map(repo)
    release_branches = _discover_release_branches(repo, max_releases=max_releases)

    if not release_branches:
        raise RuntimeError('No release/* branches found in repository.')

    fp_main_shas = set(_run_git(repo, 'rev-list', '--first-parent', main_ref).splitlines())
    merge_bases: dict[str, str] = {}
    main_forks: dict[str, str] = {}
    earliest_fork_sha: str | None = None
    earliest_fork_ts: int | None = None

    for display_name, ref in release_branches:
        mb = _run_git(repo, 'merge-base', main_ref, ref)
        fork_sha = _resolve_main_fork_commit(repo, main_ref, ref, fp_main_shas)
        merge_bases[display_name] = mb
        main_forks[display_name] = fork_sha
        fork_ts = int(_run_git(repo, 'log', '-1', '--format=%ct', fork_sha))
        if earliest_fork_ts is None or fork_ts < earliest_fork_ts:
            earliest_fork_ts = fork_ts
            earliest_fork_sha = fork_sha

    assert earliest_fork_sha is not None
    start_rev = _run_git(repo, 'rev-parse', '--verify', '--quiet', f'{earliest_fork_sha}^', check=False)
    main_range = f'{start_rev}..{main_ref}' if start_rev else f'{earliest_fork_sha}^@..{main_ref}'
    main_all = _get_branch_commits(repo, main_range, 'main', tag_map, first_parent=True)
    if not main_all:
        main_all = _get_branch_commits(repo, f'{earliest_fork_sha}..{main_ref}', 'main', tag_map, first_parent=True)

    release_all: dict[str, list[CommitInfo]] = {}
    for display_name, ref in release_branches:
        mb = merge_bases[display_name]
        rc = _get_branch_commits(repo, f'{mb}..{ref}', display_name, tag_map, first_parent=True)
        release_all[display_name] = [c for c in rc if c.sha not in fp_main_shas]

    # Detect most recent cherry-pick between main and release branches.
    latest_cp = _find_latest_cherry_pick(repo, main_ref, release_branches, merge_bases, fp_main_shas)
    main_required = set(main_forks.values())
    rel_required: dict[str, set[str]] = {name: set() for name, _ in release_branches}

    if latest_cp:
        cp_main_sha, cp_rel_branch, cp_rel_sha = latest_cp
        main_required.add(cp_main_sha)
        rel_required[cp_rel_branch].add(cp_rel_sha)

    # Detect most recent PR merge into main.
    latest_merge = _find_latest_merge(repo, main_ref, tag_map)
    feature_branch_name: str | None = None
    if latest_merge:
        merge_sha, merge_p1, feature_branch_name, feature_commits = latest_merge
        main_required.add(merge_p1)
        main_required.add(merge_sha)
    else:
        merge_sha, merge_p1, feature_commits = '', '', []

    selected_by_branch: dict[str, list[CommitInfo]] = {
        'main': _select_milestones_with_spacers(
            main_all, required_shas=main_required, max_milestones=max_commits_per_branch + len(release_branches)
        )
    }
    for display_name, _ in release_branches:
        selected_by_branch[display_name] = _select_milestones_with_spacers(
            release_all[display_name],
            required_shas=rel_required[display_name],
            max_milestones=max_commits_per_branch,
        )

    if latest_cp:
        cp_main_sha, cp_rel_branch, cp_rel_sha = latest_cp
        for c in selected_by_branch[cp_rel_branch]:
            if c.sha == cp_rel_sha:
                c.cherry_pick_of = cp_main_sha

    if latest_merge and feature_branch_name:
        selected_by_branch[feature_branch_name] = feature_commits
        for c in selected_by_branch['main']:
            if c.sha == merge_sha:
                c.merge_from = feature_branch_name
                c.highlight = True

    selected_map: dict[str, CommitInfo] = {}
    for clist in selected_by_branch.values():
        for c in clist:
            selected_map[c.sha] = c

    deps: dict[str, set[str]] = {sha: set() for sha in selected_map}
    for clist in selected_by_branch.values():
        for prev_c, curr_c in zip(clist, clist[1:]):
            deps[curr_c.sha].add(prev_c.sha)

    for display_name, _ in release_branches:
        rlist = selected_by_branch[display_name]
        if rlist and main_forks[display_name] in selected_map:
            deps[rlist[0].sha].add(main_forks[display_name])

    if latest_cp:
        cp_main_sha, _, cp_rel_sha = latest_cp
        if cp_main_sha in selected_map and cp_rel_sha in selected_map:
            deps[cp_rel_sha].add(cp_main_sha)

    if latest_merge and feature_commits:
        if merge_p1 in selected_map:
            deps[feature_commits[0].sha].add(merge_p1)
        if merge_sha in selected_map:
            deps[merge_sha].add(feature_commits[-1].sha)

    sorter = TopologicalSorter(deps)
    sorter.prepare()
    ordered: list[CommitInfo] = []
    ready: list[CommitInfo] = []
    while sorter.is_active():
        for sha in sorter.get_ready():
            ready.append(selected_map[sha])
        ready.sort(key=lambda c: (c.timestamp, c.branch != 'main', c.short_sha))
        chosen = ready.pop(0)
        ordered.append(chosen)
        sorter.done(chosen.sha)

    branch_orders: dict[str, int] = {'main': 1}
    for idx, (display_name, _) in enumerate(release_branches):
        branch_orders[display_name] = 0 if idx == 0 else idx + 1
    if feature_branch_name:
        branch_orders[feature_branch_name] = len(release_branches) + 1

    forks_at_main_sha: dict[str, list[str]] = {}
    for display_name, fork_sha in main_forks.items():
        forks_at_main_sha.setdefault(fork_sha, []).append(display_name)
    if latest_merge and feature_branch_name and merge_p1 in selected_map:
        forks_at_main_sha.setdefault(merge_p1, []).append(feature_branch_name)

    lines: list[str] = [
        '```mermaid',
        "%%{init: {'logLevel': 'debug', 'theme': 'base', 'gitGraph': {'showBranches': true, 'showCommitLabel': true, 'mainBranchOrder': 1}}}%%",
        'gitGraph',
    ]
    created_branches: set[str] = {'main'}
    emitted_ids: set[str] = set()
    current_branch = 'main'

    for c in ordered:
        if c.branch not in created_branches:
            if current_branch != 'main':
                lines.append('    checkout main')
            lines.append(f'    branch {_quote_branch(c.branch)} order: {branch_orders[c.branch]}')
            lines.append(f'    checkout {_quote_branch(c.branch)}')
            created_branches.add(c.branch)
            current_branch = c.branch
        elif c.branch != current_branch:
            lines.append(f'    checkout {_quote_branch(c.branch)}')
            current_branch = c.branch

        primary_tag = _pick_primary_tag(c.tags)
        tag_suffix = f' tag:"{primary_tag}"' if primary_tag else ''
        hl_suffix = ' type: HIGHLIGHT' if c.highlight else ''

        if c.merge_from and c.merge_from in created_branches:
            lines.append(f'    merge {_quote_branch(c.merge_from)} id:"{c.short_sha}"{tag_suffix}{hl_suffix}')
            emitted_ids.add(c.short_sha)
        elif c.cherry_pick_of and c.cherry_pick_of in selected_map:
            src_short = selected_map[c.cherry_pick_of].short_sha
            if src_short in emitted_ids:
                lines.append(f'    cherry-pick id:"{src_short}"{tag_suffix}')
                emitted_ids.add(c.short_sha)
                continue
            lines.append(f'    commit id:"{c.short_sha}"{tag_suffix}{hl_suffix}')
            emitted_ids.add(c.short_sha)
        else:
            label = c.spacer_label if c.spacer_label else c.short_sha
            lines.append(f'    commit id:"{label}"{tag_suffix}{hl_suffix}')
            emitted_ids.add(label)

        if c.branch == 'main' and c.sha in forks_at_main_sha:
            for rb_name in forks_at_main_sha[c.sha]:
                if rb_name not in created_branches:
                    if current_branch != 'main':
                        lines.append('    checkout main')
                    lines.append(f'    branch {_quote_branch(rb_name)} order: {branch_orders[rb_name]}')
                    created_branches.add(rb_name)
                    current_branch = rb_name

    lines.append('```')
    return '\n'.join(lines) + '\n'


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the Mermaid git timeline."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--repo',
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help='Path to the git repository root (default: repo root).',
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=Path(__file__).resolve().parent.parent / 'docs' / 'source' / '_generated' / 'git_timeline.md',
        help='Output Markdown file path.',
    )
    parser.add_argument('--max-releases', type=int, default=3, help='Maximum number of release/* branches to include.')
    parser.add_argument(
        '--max-commits-per-branch',
        type=int,
        default=5,
        help='Maximum milestone commits per branch.',
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

    try:
        content = generate_git_timeline(
            args.repo,
            max_releases=args.max_releases,
            max_commits_per_branch=args.max_commits_per_branch,
        )
    except Exception as exc:
        LOG.warning('Could not generate git timeline from history (%s); writing fallback notice.', exc)
        content = '```{note}\nGit timeline unavailable (shallow or non-git build environment).\n```\n'

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding='utf-8')
    LOG.info('Wrote git timeline to %s', args.output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
