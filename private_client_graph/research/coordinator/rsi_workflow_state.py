"""Checkpoint only scheduling state. Scientific inputs come from native custody."""

from collections.abc import Callable
from contextvars import Context
from functools import wraps
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError


class WorkflowState(TypedDict, total=False):
    grant: str
    cycle: int
    turn: int
    phase: str
    mode: str
    role: str
    route: str
    closure: Literal['round_limit', 'capacity_limit', 'selection']
    recovery_phase: str


class WorkflowInput(TypedDict):
    grant: str


Node = Callable[[WorkflowState], WorkflowState]
WorkflowBuilder = StateGraph[WorkflowState, None, WorkflowInput, WorkflowState]


def add_nodes(graph: StateGraph[WorkflowState, None, Any, WorkflowState],
              nodes: dict[str, Node], *, recovery: str = 'operator_recovery') -> None:
    """Pause on transient local I/O. A native receipt controls any re-entry."""
    def guarded(name: str, action: Node):
        def invoke(state: WorkflowState) -> WorkflowState:
            # Benchmark v5 also invokes graphs. Keep its state in its own custody.
            with tracing_context(enabled=False):
                return action(state)

        @wraps(action)
        def run(state: WorkflowState):
            try:
                return {'phase': name, 'recovery_phase': '', **Context().run(invoke, state)}
            except (BlockingIOError, TimeoutError):
                return Command(update={'phase': recovery, 'mode': 'recover', 'recovery_phase': name}, goto=recovery)

        return run

    for name, action in nodes.items():
        graph.add_node(name, guarded(name, action), destinations=(recovery,))

    def pause(state: WorkflowState):
        phase = state.get('recovery_phase', '')
        if phase not in nodes:
            raise JournalIntegrityError('Workflow recovery references an unknown node')
        interrupt({'reason': 'transient_local_io', 'phase': phase})
        return Command(goto=phase)

    graph.add_node(recovery, pause, destinations=tuple(nodes))


def normal_edge(graph: WorkflowBuilder, source: str, target: str) -> None:
    """Only route successful node results along the ordinary edge."""
    graph.add_conditional_edges(source, lambda state: not state.get('recovery_phase'), {True: target, False: END})
