import pytest
from fastapi.testclient import TestClient

from kyc_pipeline.api.dependencies import get_case_service
from kyc_pipeline.api.main import create_app
from tests.cases.helpers import make_service


@pytest.fixture
def api():
    service = make_service()
    app = create_app()
    app.dependency_overrides[get_case_service] = lambda: service
    with TestClient(app) as client:
        yield client


def upload(*items: tuple[str, bytes]):
    return [("files", (name, content, "application/octet-stream")) for name, content in items]


def start(api, text: bytes = b"all good") -> dict:
    response = api.post("/cases", files=upload(("id.pdf", text), ("bill.pdf", b"bill")))
    assert response.status_code == 201, response.text
    return response.json()


def test_create_case_returns_the_decision(api):
    body = start(api)
    assert body["case_id"].startswith("case-")
    assert body["status"] == "approved"
    assert body["document_count"] == 2


def test_get_case(api):
    case_id = start(api)["case_id"]
    assert api.get(f"/cases/{case_id}").json()["status"] == "approved"
    assert api.get("/cases/case-missing").status_code == 404


def test_review_flow(api):
    case_id = start(api, b"NEEDS-REVIEW")["case_id"]

    queue = api.get("/reviews").json()
    assert [c["case_id"] for c in queue] == [case_id]
    assert queue[0]["findings"][0]["rule_id"] == "KYC-ADR-003"

    response = api.post(
        f"/cases/{case_id}/review", json={"reviewer": "reviewer-1", "decision": "rejected"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert api.get("/reviews").json() == []


def test_review_errors(api):
    closed = start(api)["case_id"]
    waiting = start(api, b"NEEDS-REVIEW BROKEN-RULE")["case_id"]
    approve = {"reviewer": "r1", "decision": "approved"}

    assert api.post("/cases/case-missing/review", json=approve).status_code == 404
    assert api.post(f"/cases/{closed}/review", json=approve).status_code == 409
    # Body checked by FastAPI before the graph is touched
    assert api.post(f"/cases/{waiting}/review", json={"decision": "maybe"}).status_code == 422
    # Approving over a failed rule without a note: refused by the review step
    response = api.post(f"/cases/{waiting}/review", json=approve)
    assert response.status_code == 422
    assert "needs a note" in response.json()["detail"]
    assert api.get(f"/cases/{waiting}").json()["status"] == "needs_review"


def test_upload_errors(api):
    assert api.post("/cases", files=upload(("virus.exe", b"x"))).status_code == 422
    assert api.post("/cases", files=upload(("empty.pdf", b""))).status_code == 422
    assert api.post("/cases", files=upload(*[("d.pdf", b"x")] * 11)).status_code == 422
    assert api.post("/cases").status_code == 422


def test_processing_failure_returns_502(api):
    response = api.post("/cases", files=upload(("id.pdf", b"CRASH")))
    assert response.status_code == 502


def test_review_queue_limit_is_bounded(api):
    assert api.get("/reviews?limit=0").status_code == 422
    assert api.get("/reviews?limit=500").status_code == 422
