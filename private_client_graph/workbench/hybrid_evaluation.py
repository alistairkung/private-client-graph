"""Read-only Workbench adapter for evaluated Hybrid children."""
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.hybrid_benchmark_v4 import HybridEvaluationInputs, evaluate_hybrid_publication
from .benchmark_v4 import load_private_workload
from .hybrid_execution import replay


def prepare_evaluation(bundle: Bundle) -> HybridEvaluationInputs:
    return evaluate_hybrid_publication(bundle, load_private_workload(), replay(bundle))
