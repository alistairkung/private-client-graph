"""Checkpoint only scheduling state. Scientific inputs come from native custody."""

from typing import Literal, TypedDict

from langgraph.graph import StateGraph

class WorkflowState(TypedDict, total=False):
    grant: str
    cycle: int
    turn: int
    phase: str
    mode: str
    role: str
    route: str
    closure: Literal['round_limit', 'capacity_limit', 'selection']
    corrected_measurement: bool
    recovery_phase: str


class WorkflowInput(TypedDict):
    grant: str


WorkflowBuilder = StateGraph[WorkflowState, None, WorkflowInput, WorkflowState]
