"""Stable content commitments shared by research stage contracts."""

import hashlib
import json


def value_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':')).encode()).hexdigest()
