#!/usr/bin/env bash
# Tags the checked-out commit with the next version and makes it the current release on GitHub. BUMP: patch, minor or
# major. With --print it only prints the version.
set -euo pipefail

last=$(git tag --list 'v[0-9]*.[0-9]*.[0-9]*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -1 || true)
if [ -z "$last" ]; then
    next=v0.1.0
else
    if [ "$(git rev-parse "$last^{commit}")" = "$(git rev-parse HEAD)" ]; then
        echo "this commit is already released as $last" >&2
        exit 1
    fi
    IFS=. read -r major minor patch <<< "${last#v}"
    case "${BUMP:?patch, minor or major}" in
        major) next="v$((major + 1)).0.0" ;;
        minor) next="v$major.$((minor + 1)).0" ;;
        patch) next="v$major.$minor.$((patch + 1))" ;;
        *) echo "BUMP is patch, minor or major, not $BUMP" >&2; exit 2 ;;
    esac
fi
if [ "${1:-}" = --print ]; then echo "$next"; exit 0; fi
gh release create "$next" --repo "$GITHUB_REPOSITORY" --target "$(git rev-parse HEAD)" --title "swarm.cafe $next" \
    --generate-notes --latest
