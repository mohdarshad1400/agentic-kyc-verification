"""The KYC case graph.

    START -> classify -> extract -> validate -> route --approved/rejected--> finalize -> END
                                                    \\--needs_review--> human_review -> finalize

A fixed pipeline, not a supervisor: every case needs the same steps in the same order,
so there is nothing for an LLM to plan. The only branch is after routing.

The graph needs a checkpointer, because `human_review` pauses the case. The case ID is
used as the LangGraph thread ID, so each case has its own saved state.
"""

from collections.abc import Callable

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from kyc_pipeline.agents.review import finalize, human_review
from kyc_pipeline.agents.routing import next_step, route_case
from kyc_pipeline.agents.state import KYCState

Node = Callable[[KYCState], dict]

# Our own classes that may be loaded back from a checkpoint. LangGraph refuses to load
# other classes, so a tampered checkpoint cannot create arbitrary objects.
CHECKPOINT_TYPES = [
    ("kyc_pipeline.agents.state", "CaseDocument"),
    ("kyc_pipeline.agents.decisions", "CaseStatus"),
    ("kyc_pipeline.agents.decisions", "RoutingDecision"),
    ("kyc_pipeline.agents.decisions", "ReviewDecision"),
    ("kyc_pipeline.documents.models", "DocumentType"),
    ("kyc_pipeline.documents.models", "OCRResult"),
    ("kyc_pipeline.documents.models", "IdentityProof"),
    ("kyc_pipeline.documents.models", "AddressProof"),
    ("kyc_pipeline.documents.models", "OnboardingForm"),
    ("kyc_pipeline.validation.models", "Finding"),
    ("kyc_pipeline.validation.models", "Severity"),
]


def checkpoint_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)


def build_graph(
    classifier: Node,
    extractor: Node,
    validator: Node,
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph:
    graph = StateGraph(KYCState)
    graph.add_node("classify", classifier)
    graph.add_node("extract", extractor)
    graph.add_node("validate", validator)
    graph.add_node("route", route_case)
    graph.add_node("human_review", human_review)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "classify")
    graph.add_edge("classify", "extract")
    graph.add_edge("extract", "validate")
    graph.add_edge("validate", "route")
    graph.add_conditional_edges("route", next_step, ["human_review", "finalize"])
    graph.add_edge("human_review", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=checkpointer)


def case_config(case_id: str) -> dict:
    return {"configurable": {"thread_id": case_id}}
