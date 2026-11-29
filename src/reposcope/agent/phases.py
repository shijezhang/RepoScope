"""Canonical investigation phases and terminal states."""

STOPPED_PHASES = frozenset({"done", "await_input", "needs_attention", "cancelled", "interrupted"})
STEP_PHASES = ("plan", "investigate", "act", "assess", "review", "synthesize")
