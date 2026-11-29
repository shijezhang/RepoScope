"""Authoritative job lifecycle vocabulary shared by persistence and applications.

Agent phases are a separate state machine and deliberately not included here.
"""

TERMINAL_JOB_STATES = frozenset({"completed", "failed", "cancelled", "interrupted"})


def is_terminal_job(state):
    return state in TERMINAL_JOB_STATES
