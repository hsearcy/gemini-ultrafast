#!/usr/bin/env bash
# Install the gemini-ultrafast skill into common coding-agent skill directories
# (~/.agents/skills, ~/.claude/skills, ~/.codex/skills, ~/.grok/rules).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_SRC="${REPO_DIR}/skill"

mkdir -p "${HOME}/.agents/skills"
ln -sfn "${SKILL_SRC}" "${HOME}/.agents/skills/gemini-ultrafast"
echo "Linked ~/.agents/skills/gemini-ultrafast -> ${SKILL_SRC}"

if [ -d "${HOME}/.claude" ]; then
  mkdir -p "${HOME}/.claude/skills"
  ln -sfn "${SKILL_SRC}" "${HOME}/.claude/skills/gemini-ultrafast"
  echo "Linked ~/.claude/skills/gemini-ultrafast -> ${SKILL_SRC}"
fi

if [ -d "${HOME}/.codex" ]; then
  mkdir -p "${HOME}/.codex/skills"
  ln -sfn "${SKILL_SRC}" "${HOME}/.codex/skills/gemini-ultrafast"
  echo "Linked ~/.codex/skills/gemini-ultrafast -> ${SKILL_SRC}"
fi

if [ -d "${HOME}/.grok" ]; then
  mkdir -p "${HOME}/.grok/rules"
  ln -sfn "${SKILL_SRC}/SKILL.md" "${HOME}/.grok/rules/gemini-ultrafast.md"
  echo "Linked ~/.grok/rules/gemini-ultrafast.md -> ${SKILL_SRC}/SKILL.md"
fi
