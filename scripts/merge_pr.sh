#!/usr/bin/env bash
# Squash-merge a pull request once its required checks have passed.
#
# The required checks (`test (3.11)`, `test (3.12)`, `conventional-title`)
# are enforced by branch protection on `main`, administrators included, so
# GitHub itself refuses a merge with a failing or pending check. This
# script only waits for them: it
#
#   1. reads the PR's head commit;
#   2. waits for the required checks to be reported, then to finish;
#   3. merges with --match-head-commit, so a push made while it was
#      waiting is not merged in place of the commit that was checked.
#
# Usage: scripts/merge_pr.sh <pr-number>
set -euo pipefail

POLL_SECONDS=10
MAX_POLLS=30

pr="${1:?usage: merge_pr.sh <pr-number>}"
head_sha="$(gh pr view "$pr" --json headRefOid --jq .headRefOid)"

# A new PR has no checks for a few seconds; --watch would stop at once.
for ((poll = 1; poll <= MAX_POLLS; poll++)); do
  if ! gh pr checks "$pr" --required 2>&1 | grep -q "checks reported"; then
    break
  fi
  if ((poll == MAX_POLLS)); then
    echo "No required check was reported. Not merging PR #$pr."
    exit 1
  fi
  sleep "$POLL_SECONDS"
done

if ! gh pr checks "$pr" --required --watch --interval "$POLL_SECONDS" >/dev/null; then
  echo "A required check did not pass. Not merging PR #$pr."
  gh pr checks "$pr" --required || true
  exit 1
fi

echo "All required checks passed on $head_sha."
gh pr merge "$pr" --squash --delete-branch --match-head-commit "$head_sha"
