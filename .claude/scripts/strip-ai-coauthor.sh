#!/usr/bin/env bash
# commit-msg hook: AI araçlarının eklediği Co-authored-by ve "Generated with" satırlarını siler.
f="$1"
tmp="$(mktemp)"
awk '
{
  l = tolower($0)
  if (l ~ /^[[:space:]]*co-authored-by:/ && l ~ /(claude|anthropic|codex|openai|chatgpt|antigravity|gemini|google|copilot|cursor|aider|noreply)/) next
  if (l ~ /generated with/ && l ~ /(claude|codex|antigravity|gemini|copilot|cursor)/) next
  if ($0 ~ /🤖/) next
  print
}' "$f" > "$tmp" && cat "$tmp" > "$f"
rm -f "$tmp"
exit 0
