"""Isolate child execution and let operators acknowledge recoverable local failures."""

from collections.abc import Callable, Mapping
from contextvars import Context
from functools import wraps
from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError


def add_nodes(graph: StateGraph[Any, None, Any, Any],
              nodes: Mapping[str, Callable[..., Mapping[str, Any]]], *, recovery: str = 'operator_recovery') -> None:
    """Pause on transient local I/O. A native receipt controls any re-entry."""
    def guarded(name: str, action: Callable[..., Mapping[str, Any]]):
        def invoke(state: Any) -> Mapping[str, Any]:
            # Benchmark v5 also invokes graphs. Keep its state in its own custody.
            with tracing_context(enabled=False):
                return action(state)

        @wraps(action)
        def run(state: Any):
            try:
                return {'phase': name, 'recovery_phase': '', **Context().run(invoke, state)}
            except (BlockingIOError, TimeoutError):
                return Command(update={'phase': recovery, 'mode': 'recover', 'recovery_phase': name}, goto=recovery)

        return run

    for name, action in nodes.items():
        graph.add_node(name, guarded(name, action), destinations=(recovery,))

    def pause(state: Any):
        phase = state.get('recovery_phase', '')
        if phase not in nodes:
            raise JournalIntegrityError('Workflow recovery references an unknown node')
        interrupt({'reason': 'transient_local_io', 'phase': phase})
        return Command(goto=phase)

    graph.add_node(recovery, pause, destinations=tuple(nodes))


def normal_edge(graph: StateGraph[Any, None, Any, Any], source: str, target: str) -> None:
    """Only route successful node results along the ordinary edge."""
    graph.add_conditional_edges(source, lambda state: not state.get('recovery_phase'), {True: target, False: END})
