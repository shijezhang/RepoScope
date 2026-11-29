"""Canonical report limitation texts.

Modules that add or retire limitations by identity must import these constants.
Repeating the literals in call sites makes a wording change silently break
recovery and test-plan cleanup.
"""

TESTS_NOT_COLLECTED = "Tests have not been collected or executed for this plan"
TESTS_COLLECTED_PENDING = "Tests collected; selected tests have not completed execution"
COVERAGE_UNAVAILABLE = "No valid version-bound coverage imported; test selection must fall back conservatively"
BASE_COVERAGE_INFORMED = "Base coverage informs recommendations; head coverage is limited to actually executed tests"
PASSING_TESTS_CAVEAT = (
    "Selected tests passing does not prove all behavior safe; base/head failures need flakiness review"
)
RECOVERED_FROM_EXECUTOR = (
    "Execution recovered from persisted runner records; the original selection explanation did not survive"
)
COLLECTION_FAILED_PREFIX = "Test collection unavailable or failed: "
TEST_WORK_STOPPED_PREFIX = "Test work stopped: "


def add(report, text):
    """Append a limitation once; report limitations are a set with stable order."""
    if text not in report["limitations"]:
        report["limitations"].append(text)


def discard(report, *exact, prefixes=()):
    """Remove obsolete limitations by exact text or declared prefix."""
    report["limitations"] = [
        text
        for text in report["limitations"]
        if text not in exact and not any(text.startswith(prefix) for prefix in prefixes)
    ]
