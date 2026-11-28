#!/usr/bin/env python3
"""commit-msg hook: AI araçlarının eklediği co-author / "generated with" satırlarını siler.

pre-commit, commit mesajı dosyasının yolunu argüman olarak verir; dosya yerinde düzenlenir.
Sadece AI kalıplarına uyan satırlar silinir; insan Co-authored-by satırlarına dokunulmaz.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_AI = r"(claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codeium|windsurf|devin)"
PATTERNS = [
    re.compile(rf"^\s*co-authored-by:.*{_AI}", re.IGNORECASE),
    re.compile(rf"^\s*(🤖\s*)?generated (with|by)\b.*{_AI}", re.IGNORECASE),
    re.compile(r"^\s*claude-session:", re.IGNORECASE),
    re.compile(r"^\s*https://claude\.ai/code/", re.IGNORECASE),
]


def clean(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not any(p.search(ln) for p in PATTERNS)]
    while lines and not lines[-1].strip():  # silinen trailer'lardan kalan boş satırlar
        lines.pop()
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    for arg in argv:
        path = Path(arg)
        original = path.read_text(encoding="utf-8")
        cleaned = clean(original)
        if cleaned != original:
            path.write_text(cleaned, encoding="utf-8")
    return 0  # mesajı düzeltir, commit'i asla engellemez


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
