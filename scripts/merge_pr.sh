#!/usr/bin/env bash
# Squash-merge a pull request only after its required checks have passed.
#
# GitHub will not enforce required status checks on a private repository on
# the free plan (branch protection and rulesets both answer 403), so this
# script enforces the rule from the client side. It:
#
#   1. reads the PR's head commit;
#   2. waits until every required check has reported for that PR and none
#      is still queued or running (a check re-triggered by editing the PR
#      counts as pending again);
#   3. refuses to merge if any required check did not pass;
#   4. merges with --match-head-commit, so a push made while it was waiting
#      cannot be merged unchecked.
#
# Usage: scripts/merge_pr.sh <pr-number>
set -euo pipefail

REQUIRED_CHECKS=("test (3.11)" "test (3.12)" "conventional-title")
POLL_SECONDS=10
MAX_POLLS=180

pr="${1:?usage: merge_pr.sh <pr-number>}"
head_sha="$(gh pr view "$pr" --json headRefOid --jq .headRefOid)"

# Prints one of: pass, fail, pending, missing.
check_state() {
  local name="$1" buckets
  buckets="$(gh pr checks "$pr" --json name,bucket \
    --jq ".[] | select(.name == \"$name\") | .bucket" 2>/dev/null || true)"
  if [[ -z "$buckets" ]]; then
    echo missing
  elif grep -qx pending <<<"$buckets"; then
    echo pending
  elif grep -qvx pass <<<"$buckets"; then
    echo fail
  else
    echo pass
  fi
}

for ((poll = 1; poll <= MAX_POLLS; poll++)); do
  waiting=0
  for name in "${REQUIRED_CHECKS[@]}"; do
    state="$(check_state "$name")"
    case "$state" in
      pass) ;;
      fail)
        echo "Required check failed: $name. Not merging PR #$pr."
        exit 1
        ;;
      *) waiting=1 ;;
    esac
  done
  if ((waiting == 0)); then
    break
  fi
  if ((poll == MAX_POLLS)); then
    echo "Required checks did not finish in time. Not merging PR #$pr."
    exit 1
  fi
  sleep "$POLL_SECONDS"
done

echo "All required checks passed on $head_sha."
gh pr merge "$pr" --squash --delete-branch --match-head-commit "$head_sha"
