import json

import pytest

from private_client_graph.research.artifacts import checksum, write_json_once
from private_client_graph.research.reflector_no_echo_pilot import verify_pilot_file


def test_verify_freeze_rejects_semantically_equal_changes_to_committed_bytes(tmp_path):
    plan = {'requests': [{'request': {'model': 'deepseek-flash', 'stream': False}}]}
    target = tmp_path / 'frozen.json'
    write_json_once(target, plan)
    assert verify_pilot_file(target, plan) == checksum(target.read_bytes())

    for updated in ({'stream': False, 'model': 'deepseek-flash'}, {'model': 'deepseek-flash', 'stream': 0}):
        modified = {'requests': [{'request': updated}]}
        assert modified == plan
        target.write_text(json.dumps(modified, indent=2) + '\n')
        with pytest.raises(ValueError, match='commitments differ'):
            verify_pilot_file(target, plan)
