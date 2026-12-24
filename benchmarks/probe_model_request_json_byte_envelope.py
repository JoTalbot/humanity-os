#!/usr/bin/env python3
"""Measure JSON/UTF-8 byte envelopes for character-bounded model inputs.

This is a serialization probe, not a provider-token or production-load benchmark.
"""
from __future__ import annotations

import json

PROMPT_CHARS = 20_000
SYSTEM_CHARS = 4_000

PROFILES = {
    "ascii": "A",
    "cyrillic": "Ж",
    "cjk": "漢",
    "emoji": "😀",
    "json-control": "\\x01",
}


def main() -> None:
    print(
        "profile,prompt_chars,system_chars,field_utf8_bytes,"
        "json_utf8_bytes,json_ascii_escaped_bytes,escaped_bytes_per_field_char"
    )
    for name, character in PROFILES.items():
        prompt = character * PROMPT_CHARS
        system_instruction = character * SYSTEM_CHARS
        payload = {
            "prompt": prompt,
            "system_instruction": system_instruction,
        }
        field_chars = len(prompt) + len(system_instruction)
        field_utf8_bytes = len(prompt.encode("utf-8")) + len(
            system_instruction.encode("utf-8")
        )
        compact_utf8 = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        ascii_escaped = json.dumps(
            payload, ensure_ascii=True, separators=(",", ":")
        ).encode("utf-8")
        ratio = len(ascii_escaped) / field_chars
        print(
            f"{name},{len(prompt)},{len(system_instruction)},"
            f"{field_utf8_bytes},{len(compact_utf8)},"
            f"{len(ascii_escaped)},{ratio:.3f}"
        )


if __name__ == "__main__":
    main()
