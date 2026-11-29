"""Loss-aware source metadata projection; never synthesize facts from omitted bodies."""

from reposcope.evidence import SOURCE_FIELDS as EVIDENCE_SOURCE_FIELDS

SOURCE_FIELDS = set(EVIDENCE_SOURCE_FIELDS)


def source_metadata_view(value):
    """Return a copy with whole source bodies omitted, plus the omitted-unit count.

    This handles paired windows and nested source records. The original artifact is
    unchanged. It does not split code or turn a pointer into inspected evidence.
    """
    if isinstance(value, dict):
        is_source = SOURCE_FIELDS <= value.keys()
        result, count = {}, int(is_source)
        for key, item in value.items():
            if is_source and key == "source":
                continue
            result[key], nested = source_metadata_view(item)
            count += nested
        if is_source:
            result["source_body_omitted"] = True
        return result, count
    if isinstance(value, list):
        result, count = [], 0
        for item in value:
            projected, nested = source_metadata_view(item)
            result.append(projected)
            count += nested
        return result, count
    return value, 0
