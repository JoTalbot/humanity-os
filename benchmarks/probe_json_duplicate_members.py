"""Python-side duplicate-member rejection probe for raw JSON inputs."""

from __future__ import annotations

import json
from typing import Any


def reject_duplicate_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object only when every member name is unique at this level."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object member: {key!r}")
        result[key] = value
    return result


def parse_json_rejecting_duplicates(raw: str) -> Any:
    """Parse raw JSON while rejecting duplicate keys in every nested object."""
    return json.loads(raw, object_pairs_hook=reject_duplicate_members)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.cases <= 100:
        raise ValueError("cases must be in [1, 100]")
    samples = [
        '{"a":1}',
        '{"a":1,"a":2}',
        '{"outer":{"x":1,"x":2}}',
        '[{"a":1},{"b":2}]',
        '{"a":{"b":[1,2,3]}}',
        '{"\\u0061":1,"a":2}',
    ][: args.cases]
    accepted = rejected = 0
    for raw in samples:
        try:
            parse_json_rejecting_duplicates(raw)
            accepted += 1
        except ValueError:
            rejected += 1
    print(json.dumps({"cases": len(samples), "accepted": accepted, "rejected": rejected}))


if __name__ == "__main__":
    main()
