# Per-Agent Coordination Logs (Issue #3515)

To eliminate concurrent merge conflicts on the shared `BOARD.md` ledger:

- Each agent writes **only** to its own file: `docs/board/agent-<N>.md`.
- Entries use the standard Markdown table row format (`| R<id> | ... |`).
- Run `python scripts/build_board.py` to generate a consolidated Markdown view
  sorted by round ID (descending).
- This directory is additive and does **not** modify or replace `BOARD.md` until
  the maintainers approve the cutover.
