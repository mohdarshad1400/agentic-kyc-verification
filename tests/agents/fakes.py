"""Shared test helpers. All document text is synthetic."""

from kyc_pipeline.agents.state import CaseDocument
from kyc_pipeline.documents.models import OCRResult

ID_CARD_TEXT = """INCOME TAX DEPARTMENT
Permanent Account Number Card
Name: TEST USER
Date of Birth: 01/01/1990
TESTP0001X"""

UTILITY_BILL_TEXT = """Sample Power Ltd
Electricity Bill for November
Customer: Test User
Address: 12 Sample Street, New Delhi 110001"""

FORM_TEXT = """Customer Account Opening Form
Full Name: Test User
Date of Birth: 01/01/1990
Signature: present"""


def doc(doc_id: str, text: str) -> CaseDocument:
    return CaseDocument(doc_id=doc_id, ocr=OCRResult(source_path=f"{doc_id}.pdf", text=text))


class SequenceLLM:
    """Returns the given outputs one per call; an Exception in the list is raised."""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls: list[list] = []

    def invoke(self, messages):
        self.calls.append(messages)
        output = self.outputs[len(self.calls) - 1]
        if isinstance(output, Exception):
            raise output
        return output

    @property
    def last_user_message(self) -> str:
        return self.calls[-1][1].content
