#!/usr/bin/env bash
# Replay the verified stack without moving a local or remote branch.
# The final merge commit goes to stdout, diagnostics go to stderr.
set -euo pipefail

if [[ $# -ne 1 || ! $1 =~ ^[0-9a-f]{40}$ ]]; then
    printf 'Usage: bash scripts/rehearse_integration.sh PHASE_6_HEAD_SHA\n' >&2
    exit 2
fi

main=6b7bfe362a24de5900117a7a25510a21b27ce4ff
heads=(
    dd081df27d30ed27d803804c8e7acce33151d8eb
    7bf34fca021675f5603aa6d99bc75f73cc911b89
    41451f28dcdc222ef4603b02d48591cb7e0d197b
    aa23b4e5648dbfe85138b201ba3293f3cabce1b4
    13be329a3097c311efa0e390f10a74348f24360d
    c24aa9d2cd67bb5aaaf86af7b45c927522c0c6e1
    3d2edc6a7dc4b5a19afb966f1f80094af8d82ff0
    139c876f4eedb1ab4d5975437f4aad4c37ee82a5
    7de29c44fd24310cdce3b72067eb8329118a2fcd
    3394028e662326a9460cd7a65e0326162d2f5092
    241fea511585b3f09ff6e94f902cfa79992843d5
    4a08afab2c1be17a4aee45dca05d7f52aca46487
    "$1"
)

if [[ $(git rev-parse refs/remotes/origin/main) != "$main" ]]; then
    printf 'origin/main differs from the reviewed base. Refresh preflight before proceeding.\n' >&2
    exit 1
fi

export GIT_AUTHOR_NAME='Portfolio Risk Lab integration rehearsal'
export GIT_AUTHOR_EMAIL='rehearsal@example.invalid'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

previous="$main"
integrated="$main"
for index in "${!heads[@]}"; do
    head="${heads[index]}"
    number=$((index + 1))
    if [[ "$head" = "$previous" || $(git merge-base "$integrated" "$head") != "$previous" ]]; then
        printf 'Unexpected phase-only merge base for PR #%s.\n' "$number" >&2
        exit 1
    fi
    tree=$(git merge-tree --write-tree "$integrated" "$head")
    if [[ "$tree" != "$(git rev-parse "$head^{tree}")" ]]; then
        printf 'Rehearsal tree differs from the reviewed PR #%s head.\n' "$number" >&2
        exit 1
    fi
    stamp=$(git show -s --format=%cI "$head")
    integrated=$(GIT_AUTHOR_DATE="$stamp" GIT_COMMITTER_DATE="$stamp" \
        git -c commit.gpgsign=false commit-tree "$tree" -p "$integrated" -p "$head" \
        -m "Integration rehearsal for PR #$number")
    printf 'PR #%s %s %s\n' "$number" "$head" "$(git diff --shortstat "$previous" "$head")" >&2
    previous="$head"
done
printf '%s\n' "$integrated"
