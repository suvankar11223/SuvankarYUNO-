#!/usr/bin/env bash
# Restore the pinned reference clones. Existing clones are checked, never re-downloaded.
# Upstream agent config (.claude, CLAUDE.md, skills) is left out of the checkout, because
# Claude Code loads it automatically once a file in that directory is read.
# Usage: bash docs/engineering/fetch-references.sh [target-dir]
set -euo pipefail

root="${1:-$(cd "$(dirname "$0")/../.." && pwd)/.references/ai-engineering}"
mkdir -p "$root"

fetch() { # name url sha pattern...
  local name=$1 url=$2 sha=$3 dir="$root/$1"
  shift 3
  if [ -d "$dir/.git" ]; then
    local head
    head=$(git -C "$dir" rev-parse HEAD)
    [ "$head" = "$sha" ] || { echo "MISMATCH $name: at $head, expected $sha" >&2; return 1; }
    [ -z "$(git -C "$dir" status --porcelain)" ] || { echo "MODIFIED $name: reference files changed" >&2; return 1; }
    echo "ok $name $sha"
    return
  fi
  git init -q "$dir"
  git -C "$dir" config core.longpaths true
  git -C "$dir" remote add origin "$url"
  git -C "$dir" fetch -q --depth 1 --filter=blob:none origin "$sha"
  printf '%s\n' "$@" \
    '!.claude/' '!.agents/' '!.gemini/' '!.cursor/' '!.github/' \
    '!CLAUDE*.md' '!AGENTS*.md' '!GEMINI.md' '!SKILL.md' '!.mcp.json' |
    git -C "$dir" sparse-checkout set --no-cone --stdin
  git -C "$dir" checkout -q --detach "$sha"
  echo "fetched $name $sha"
}

fetch pydantic-ai https://github.com/pydantic/pydantic-ai.git \
  4d81a9c27e31ff48037cf78c0077e225a358781b \
  /LICENSE /README.md /docs/ /pydantic_ai_slim/ /pydantic_evals/ '/tests/*.py' '!/tests/*/' \
  /src/pydantic_ai_harness/pydantic_ai_harness/memory/ \
  /src/pydantic_ai_harness/pydantic_ai_harness/conversation_store/ \
  '!*.png' '!*.svg' '!*.gif' '!*.jpg'

fetch 12-factor-agents https://github.com/humanlayer/12-factor-agents.git \
  d20c728368bf9c189d6d7aab704744decb6ec0cc \
  /LICENSE /README.md /content/ /packages/

fetch learn-claude-code https://github.com/shareAI-lab/learn-claude-code.git \
  448c75bb596917ad196cc1fb7558f459c5c50fdd \
  /LICENSE /README.md '/s*/' /tests/ /docs/ '!/skills/' '!*.png' '!*.svg' '!README-*.md' '!README.zh*' '!README.ja*'
