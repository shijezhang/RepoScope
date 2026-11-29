"""Optional LangGraph control backend; the AgentJournal remains the authority."""

from typing import TypedDict

from reposcope.agent.phases import STEP_PHASES, STOPPED_PHASES
from reposcope.config import RepoScopeError


class ControlPointer(TypedDict):
    run_id: str
    phase: str
    version: int


def run(runtime):
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import Command, interrupt
        from langsmith import tracing_context
    except ImportError as exc:
        raise RepoScopeError("agent_backend_unavailable", "Install the optional agent extra for LangGraph") from exc

    def pointer():
        state = runtime.journal.load(runtime.run_id)
        runtime.state = state
        return {"run_id": runtime.run_id, "phase": state["phase"], "version": state["version"]}

    def advance(expected_phase):
        def node(control):
            # Journal may be ahead of the framework checkpoint after a crash.
            # Route to its authoritative phase without repeating the old node.
            if runtime.journal.load(runtime.run_id)["phase"] == expected_phase:
                runtime.step()
            return pointer()

        return node

    def await_input(control):
        state = runtime.journal.load(runtime.run_id)
        if state["phase"] == "await_input":
            interrupt({"run_id": runtime.run_id, "approval": state["approval"], "version": state["version"]})
        return pointer()

    def route(control):
        phase = control["phase"]
        return END if phase in STOPPED_PHASES - {"await_input"} else phase

    graph = StateGraph(ControlPointer)
    for phase in STEP_PHASES:
        graph.add_node(phase, advance(phase))
    graph.add_node("await_input", await_input)
    routes = {phase: phase for phase in (*STEP_PHASES, "await_input")}
    routes[END] = END
    graph.add_conditional_edges(START, route, routes)
    for phase in (*STEP_PHASES, "await_input"):
        graph.add_conditional_edges(phase, route, routes)
    with SqliteSaver.from_conn_string(str(runtime.store.settings.home / "agent-checkpoints.sqlite3")) as saver:
        compiled = graph.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": runtime.run_id}, "recursion_limit": 100}
        checkpoint = compiled.get_state(config)
        if checkpoint.values and checkpoint.next:
            pending_interrupt = any(task.interrupts for task in checkpoint.tasks)
            value = (
                Command(resume={"version": runtime.state["version"]})
                if pending_interrupt and runtime.state["phase"] != "await_input"
                else None
            )
        else:
            value = pointer()
        # RepoScope traces are local unless its explicit OTLP export command is used.
        with tracing_context(enabled=False):
            compiled.invoke(value, config)
        pointer()
