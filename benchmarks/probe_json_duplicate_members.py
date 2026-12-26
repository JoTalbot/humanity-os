"""Python-side duplicate-member rejection probe for raw JSON inputs."""

from __future__ import annotations

import json
from typing import Any

MAX_INPUT_BYTES = 1_048_576
MAX_NESTING_DEPTH = 128


def reject_duplicate_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object only when every member name is unique at this level."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object member: {key!r}")
        result[key] = value
    return result


def _check_resource_limits(raw: str) -> None:
    """Bound UTF-8 input size and syntactic container depth before json.loads."""
    try:
        input_size = len(raw.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as error:
        raise ValueError("JSON input must contain Unicode scalar text") from error
    if input_size > MAX_INPUT_BYTES:
        raise ValueError(f"maximum JSON input size exceeded ({MAX_INPUT_BYTES} bytes)")

    depth = 0
    in_string = False
    escaped = False
    for char in raw:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_NESTING_DEPTH:
                raise ValueError(f"maximum JSON nesting depth exceeded ({MAX_NESTING_DEPTH})")
        elif char in "]}":
            depth = max(0, depth - 1)


def reject_nonstandard_constant(token: str) -> None:
    """Reject Python json's non-standard NaN/Infinity extensions."""
    raise ValueError(f"non-standard JSON constant is not permitted: {token}")


def parse_json_rejecting_duplicates(raw: str) -> Any:
    """Parse bounded strict JSON while rejecting duplicate keys at every depth."""
    _check_resource_limits(raw)
    return json.loads(
        raw,
        object_pairs_hook=reject_duplicate_members,
        parse_constant=reject_nonstandard_constant,
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, choices=range(1, 7), default=6)
    args = parser.parse_args()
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
