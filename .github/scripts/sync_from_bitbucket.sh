#!/usr/bin/env bash
# Stateless Bitbucket -> GitHub branch/tag mirror for an internal NRAO host.
# Runs in --preserve-github-only (fast-forward only) mode; rebased Bitbucket
# branches are skipped and can be synced via: sync_bitbucket_refs.py --branch <name> --setup-gh-auth
#
# Required environment variables:
#   GH_TOKEN       GitHub PAT with Contents:R/W on ra-pipeline/pipeline
#
# Optional environment variables:
#   BITBUCKET_URL  Override Bitbucket Git URL (default: https://open-bitbucket.nrao.edu/scm/pipe/pipeline.git)
#   GH_REPO        Override GitHub repo (default: ra-pipeline/pipeline)
#   DRY_RUN        Set to "true" to preview changes without pushing
#
# Example crontab (every 15 minutes):
#   */15 * * * * GH_TOKEN=... /path/to/pipeline/.github/scripts/sync_from_bitbucket.sh >> /tmp/bb-gh-sync.log 2>&1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

args=(
  --preserve-github-only
  --verify-main
  --setup-gh-auth
  --skip-if-unreachable
)

if [[ "${DRY_RUN:-false}" == "true" ]]; then
  args+=(--dry-run)
fi

python3 "$SCRIPT_DIR/sync_bitbucket_refs.py" "${args[@]}"
