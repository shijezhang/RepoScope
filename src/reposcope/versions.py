"""Authoritative identities for persisted artifacts and investigation protocol requests.

Version literals live here so models, parsers and wire adapters cannot drift.
Changing any value is an explicit compatibility event and requires migration.
"""

PARSER_VERSION = "ast312-resolver-v5"
INVESTIGATION_SCHEMA_VERSION = "investigation-v2"
INVESTIGATION_PROMPT_VERSION = "investigation-v17-method-context"
REPORT_SCHEMA_VERSION = "analysis-report-v1"
