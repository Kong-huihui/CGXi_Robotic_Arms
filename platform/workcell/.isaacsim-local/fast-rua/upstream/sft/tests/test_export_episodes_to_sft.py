"""The last transcript can have fewer pictures than the model saw at an earlier turn."""

import json
from collections import Counter
from pathlib import Path

import pytest
from sft.scripts.export_episodes_to_sft import ImageStore, export_episode, sha256_bytes


@pytest.mark.parametrize(
    "record",
    ["complete", "no_events", "missing_file", "ambiguous", "truncated", "missing_reply", "bad_drop", "earlier_drop"],
)
def test_picture_dropped_between_replies(tmp_path: Path, record: str):
    pictures = tmp_path / "pictures"
    pictures.mkdir()
    if record != "missing_file":
        (pictures / "004_look.jpg").write_bytes(b"look")
    if record == "ambiguous":
        (pictures / "004_crop.jpg").write_bytes(b"crop")

    placeholder = {
        "type": "text",
        "text": "[picture 4 removed to keep the conversation small; call look() again for a current one]",
    }
    fn = {"name": "python", "arguments": {"code": "robot.look()"}}
    transcript = [
        {"role": "system", "content": "Task"},
        {"role": "user", "content": "Task card"},
        {"role": "assistant", "content": "No call"},
        # A literal copy in the user's text is not a picture.
        {"role": "user", "content": [placeholder, {"type": "text", "text": "[picture 4: look]"}, placeholder]},
        {"role": "assistant", "tool_calls": [{"id": "a", "function": fn}]},
        {"role": "tool", "tool_call_id": "a", "content": "ok"},
        {"role": "assistant", "tool_calls": [{"id": "b", "function": fn}]},
    ]
    (tmp_path / "result.json").write_text(json.dumps({"success": True}))
    (tmp_path / "transcript.json").write_text(json.dumps(transcript))
    events = [
        {"kind": "reply", "turn": 1},
        {"kind": "reply", "turn": 2},
        {"kind": "pictures_dropped", "numbers": [4]},
        {"kind": "reply", "turn": 3},
    ]
    if record != "no_events":
        if record == "missing_reply":
            del events[1]
        if record == "bad_drop":
            events[2]["numbers"] = None
        if record == "earlier_drop":
            events[1], events[2] = events[2], events[1]
        log = "\n".join(map(json.dumps, events))
        (tmp_path / "events.jsonl").write_text(log[:-1] if record == "truncated" else log)

    _, rows = export_episode(
        tmp_path,
        1,
        ImageStore(tmp_path / "out"),
        include_failed=False,
        keep_action_errors=False,
        images_max=20,
        images_low=14,
        stats=Counter(),
    )
    assert [row["meta"]["turn_index"] for row in rows] == [1, 2]
    assert rows[0]["messages"][3]["content"][0] == placeholder
    assert rows[0]["images"] == ([f"images/{sha256_bytes(b'look')}.jpg"] if record == "complete" else [])
    assert rows[1]["images"] == []
    assert rows[1]["messages"][3]["content"][-1] == placeholder
