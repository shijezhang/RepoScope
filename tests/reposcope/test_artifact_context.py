from reposcope.agent.artifact_context import source_metadata_view


def test_nested_source_projection_keeps_identities_and_never_changes_original():
    source = {
        "snapshot_id": "snapshot",
        "path": "a.py",
        "start": 1,
        "end": 2,
        "content_hash": "hash",
        "source": "whole source",
        "evidence_id": "eid",
    }
    payload = {
        "change_window": {"base": source, "head": {**source, "snapshot_id": "other"}},
        "other": [source],
        "hunk_ranges": [{"old_start": 1}],
    }
    projected, count = source_metadata_view(payload)
    assert count == 3
    assert projected["change_window"]["base"]["evidence_id"] == "eid"
    assert projected["change_window"]["head"]["snapshot_id"] == "other"
    assert projected["change_window"]["base"]["source_body_omitted"] is True
    assert "source" not in projected["other"][0]
    assert payload["change_window"]["base"]["source"] == "whole source"


def test_non_source_fields_are_not_silently_reinterpreted_as_code():
    payload = {"source": "a label", "messages": [{"content": "plain artifact text"}]}
    projected, count = source_metadata_view(payload)
    assert count == 0 and projected == payload
    assert projected is not payload
