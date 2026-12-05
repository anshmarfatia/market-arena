#!/usr/bin/env bash
# Check that a pull request title is a valid Conventional Commits subject.
#
# PRs are squash-merged, so the title becomes the commit subject on main,
# with " (#<number>)" appended by GitHub. The limit is checked on that final
# subject, not on the bare title.
#
# Usage: check_pr_title.sh "<title>" <pr-number>
set -euo pipefail

title="$1"
number="$2"

types='feat|fix|test|docs|chore|refactor'
pattern="^(${types})(\([a-z0-9._-]+\))?!?: [^ ].*$"
max_length=72

if [[ ! "$title" =~ $pattern ]]; then
  echo "PR title is not a Conventional Commits subject: $title"
  echo "Expected: <type>[(scope)][!]: <description>, with type one of: ${types//|/, }"
  exit 1
fi

subject="$title (#$number)"
if (( ${#subject} > max_length )); then
  echo "Squash-merge subject is ${#subject} characters; the limit is $max_length:"
  echo "  $subject"
  exit 1
fi

echo "OK: $subject"
