"""Verify that the successful CI shards cover their agreed collections exactly once."""

from collections import Counter
import json
from pathlib import Path
import sys


def verify_reports(directory: Path, suites: dict[str, int]) -> None:
    expected_paths = {
        directory / f"{suite}-{index}.json"
        for suite, count in suites.items()
        for index in range(count)
    }
    if set(directory.glob("*.json")) != expected_paths:
        raise ValueError("Missing or unexpected CI shard reports")

    seen: set[str] = set()
    for suite, count in suites.items():
        reports = [
            json.loads((directory / f"{suite}-{index}.json").read_text())
            for index in range(count)
        ]
        collected = reports[0]["collected"]
        if not collected or any(report["collected"] != collected for report in reports):
            raise ValueError(f"{suite} shards reported different collections")
        if len(set(collected)) != len(collected) or seen.intersection(collected):
            raise ValueError(f"{suite} collection contains duplicate test IDs")
        if Counter(node for report in reports for node in report["selected"]) != Counter(collected):
            raise ValueError(f"{suite} shards must select every collected test exactly once")
        seen.update(collected)
        print(f"{suite}: {count} shards cover {len(collected)} tests exactly once")


if __name__ == "__main__":
    verify_reports(Path(sys.argv[1]), dict(
        (suite, int(count)) for suite, count in (entry.split(":") for entry in sys.argv[2:])
    ))
