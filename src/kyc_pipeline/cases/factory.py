"""Build the real case service: Azure agents, Postgres case records and checkpoints."""

from langgraph.checkpoint.postgres import PostgresSaver

from kyc_pipeline.agents.classification import ClassificationAgent
from kyc_pipeline.agents.extraction import ExtractionAgent
from kyc_pipeline.agents.graph import build_graph, checkpoint_serializer
from kyc_pipeline.agents.validation import ValidationAgent
from kyc_pipeline.cases.service import CaseService
from kyc_pipeline.cases.store import PostgresCaseStore, open_pool
from kyc_pipeline.config import Settings
from kyc_pipeline.core.llm import build_chat_model
from kyc_pipeline.documents.ocr import DocumentIntelligenceOCR
from kyc_pipeline.rules.embedder import AzureOpenAIEmbedder
from kyc_pipeline.rules.search import RuleSearch


def build_rule_search(settings: Settings) -> RuleSearch:
    embedder = AzureOpenAIEmbedder.from_settings(settings.azure_openai)
    return RuleSearch.from_settings(settings.azure_search, embedder)


def build_case_service(settings: Settings) -> CaseService:
    pool = open_pool(settings.database_url.get_secret_value())

    checkpointer = PostgresSaver(pool, serde=checkpoint_serializer())
    checkpointer.setup()
    store = PostgresCaseStore(pool)
    store.setup()

    chat_model = build_chat_model(settings.azure_openai)
    graph = build_graph(
        ClassificationAgent.from_chat_model(chat_model),
        ExtractionAgent.from_chat_model(chat_model),
        ValidationAgent.from_chat_model(build_rule_search(settings), chat_model),
        checkpointer,
    )
    ocr = DocumentIntelligenceOCR(settings.doc_intelligence)
    return CaseService(graph, store, checkpointer, read_document=ocr.read, on_close=pool.close)
