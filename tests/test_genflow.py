import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import answer, main, retrieval
from app.store import parse

CHAT = """[03/12/26, 11:12:00 AM] Mira: The review is Friday. #Atlas
Bring notes
12/03/2026, 11:20 - Jay: The budget is 8200. #Atlas
12/03/2026, 11:21 - Mira: Lunch at noon"""
AUTH = {"Authorization": "Bearer " + "a" * 40}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GENFLOW_DATA", str(tmp_path))
    monkeypatch.setenv("GENFLOW_KEYS", "a" * 40 + "," + "b" * 40)
    monkeypatch.setenv("GENFLOW_MODEL", "")
    monkeypatch.setenv("GENFLOW_EMBED", "")
    with TestClient(main.create_app(), headers=AUTH) as c:
        yield c


def upload(c, text=CHAT):
    return c.post("/api/chat", headers={"Content-Type": "text/plain"}, content=text)


def test_parser():
    rows = parse("\ufeff" + CHAT)
    assert len(rows) == 3 and rows[0][2].endswith("\nBring notes")
    assert rows[1][1] == "Jay"


def test_require_auth(client):
    assert (
        client.get("/api/chat", headers={"Authorization": "Bearer bad"}).status_code
        == 401
    )
    assert client.get("/readyz").status_code == 200
    assert "frame-ancestors" in client.get("/").headers["content-security-policy"]


def test_isolation(client):
    upload(client)
    assert (
        client.get("/api/chat", headers={"Authorization": "Bearer " + "b" * 40}).json()[
            "total"
        ]
        == 0
    )
    assert client.get("/api/chat").json()["total"] == 3


def test_restart(client):
    upload(client)
    with TestClient(main.create_app(), headers=AUTH) as other:
        assert other.get("/api/chat").json()["total"] == 3


@pytest.mark.parametrize(
    "body,code", [(b"broken", 422), (b"\xff", 422), (b"a" * (main.LIMIT + 1), 413)]
)
def test_rejected_import_preserves_data(client, body, code):
    upload(client)
    assert upload(client, body).status_code == code
    assert client.get("/api/chat").json()["total"] == 3


def test_replace_delete(client):
    upload(client)
    upload(client, "1/2/26, 10:30 - A: Eclipse")
    assert (
        client.post("/api/ask", json={"question": "budget"}).json()["mode"]
        == "no_match"
    )
    assert client.delete("/api/chat").json()["total"] == 0
    assert (
        client.post("/api/search", json={"question": "Eclipse"}).json()["sources"] == []
    )


def test_graph(client):
    upload(client)
    hits = client.post(
        "/api/search", json={"question": "review", "mode": "graph"}
    ).json()["sources"]
    assert hits[0]["id"] == 1
    assert hits[1]["path"] == {"from_message": 1, "via": "topic:atlas"}
    assert hits[2]["path"]["via"] == "person:mira"


def test_vector_only_hit(client, monkeypatch):
    def fake(texts, *args):
        return [
            np.array([1, 0] if ("budget" in s or "cost" in s) else [0, 1], dtype="<f4")
            for s in texts
        ]

    monkeypatch.setenv("GENFLOW_EMBED", "test")
    monkeypatch.setattr(main, "embed", fake)
    monkeypatch.setattr(retrieval, "embed", fake)
    with TestClient(main.create_app(), headers=AUTH) as c:
        assert upload(c).json()["vectors"] == 3
        assert c.post("/api/search", json={"question": "cost"}).json()["sources"][0][
            "matched_by"
        ] == ["vector"]
        assert c.post("/api/search", json={"question": "budget"}).json()["sources"][0][
            "matched_by"
        ] == ["keyword", "vector"]


def test_rate_limit(client):
    for _ in range(60):
        assert client.get("/api/chat").status_code == 200
    assert client.get("/api/chat").status_code == 429


@pytest.mark.parametrize("question", ["", " ", "a" * 501])
def test_question_bounds(client, question):
    assert client.post("/api/ask", json={"question": question}).status_code == 422


def test_quote_validation(monkeypatch):
    hits = [{"body": "Friday"}]

    def fake(*args, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", "http://test"),
            json={"message": {"content": '{"source":1,"quote":"Tuesday"}'}},
        )

    monkeypatch.setattr(httpx.Client, "post", fake)
    assert answer.answer("when", hits, "test", "http://test")["mode"] == "search_only"


def test_outage(monkeypatch):
    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx.Client, "post", offline)
    assert (
        answer.answer(
            "where", [{"body": "here", "sender": "a"}], "test", "http://test"
        )["mode"]
        == "search_only"
    )


def test_followup_and_abstain(monkeypatch):
    steps = []

    def retrieve(store, q, *args):
        steps.append(q)
        return [{"id": 1, "body": "review Friday", "sender": "A"}], ["keyword"]

    monkeypatch.setattr(answer, "retrieve", retrieve)
    monkeypatch.setattr(
        answer, "plan", lambda *a: answer.Plan(action="refine", query="review")
    )
    monkeypatch.setattr(
        answer, "answer", lambda *a: {"mode": "verified_quote", "citation": 1}
    )
    monkeypatch.setattr(
        answer,
        "agent_evidence",
        lambda *a: [{"citation": 1, "answer": "review Friday"}],
    )
    result = answer.investigate(None, "review password", "agent", "test", "", "")
    assert steps == ["review password", "review"] and result["mode"] == "abstain"


def test_missing_key(tmp_path, monkeypatch):
    monkeypatch.setenv("GENFLOW_DATA", str(tmp_path))
    monkeypatch.delenv("GENFLOW_KEYS", raising=False)
    with pytest.raises(RuntimeError):
        main.create_app()


def make_document(kind):
    from io import BytesIO

    from docx import Document
    from reportlab.pdfgen.canvas import Canvas

    data = BytesIO()
    if kind == "PDF":
        pdf = Canvas(data)
        pdf.drawString(40, 700, "Project overview")
        pdf.showPage()
        pdf.drawString(40, 700, "The password rotation deadline is Friday.")
        pdf.save()
    else:
        doc = Document()
        doc.add_paragraph("Project overview")
        doc.add_paragraph("The password rotation deadline is Friday.")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Owner"
        table.cell(0, 1).text = "Mira"
        doc.save(data)
    return data.getvalue()


@pytest.mark.parametrize("kind,location", [("PDF", "Page 2"), ("DOCX", "Paragraph 2")])
def test_document(client, kind, location):
    mime = main.PDF if kind == "PDF" else main.DOCX
    r = client.post(
        "/api/chat", headers={"Content-Type": mime}, content=make_document(kind)
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/chat").json()["name"] == kind
    for mode in ["keyword", "graph", "hybrid", "agent"]:
        hits = client.post(
            "/api/ask", json={"question": "deadline", "mode": mode}
        ).json()["sources"]
        assert len(hits) == 1 and hits[0]["stamp"] == location
        assert "Friday" in hits[0]["body"]
    if kind == "DOCX":
        row = client.post("/api/search", json={"question": "Mira"}).json()["sources"][0]
        assert row["stamp"] == "Table 1, row 1" and "Owner | Mira" in row["body"]


@pytest.mark.parametrize("mime", [main.PDF, main.DOCX])
def test_invalid_document(client, mime):
    upload(client)
    assert (
        client.post(
            "/api/chat", headers={"Content-Type": mime}, content=b"invalid"
        ).status_code
        == 422
    )
    assert client.get("/api/chat").json()["total"] == 3


@pytest.mark.parametrize("encrypted", [True, False])
def test_unreadable_pdf(client, encrypted):
    from io import BytesIO

    from pypdf import PdfWriter

    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=200)
    if encrypted:
        pdf.encrypt("test")
    out = BytesIO()
    pdf.write(out)
    r = client.post(
        "/api/chat", headers={"Content-Type": main.PDF}, content=out.getvalue()
    )
    assert r.status_code == 422
    assert ("unlocked" if encrypted else "OCR") in r.json()["detail"]


def test_pdf_layout():
    import pymupdf

    from app.documents import read_document

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 40), "Introduction")
    page.insert_text((50, 80), "Agent behaviour", fontname="hebo")
    page.insert_text(
        (50, 110),
        "Real-world agents face uncertain environ-\nments,limited information and time.",
    )
    rows = read_document(doc.tobytes(), "PDF")
    assert len(rows) == 2
    assert (
        rows[1][2]
        == "Agent behaviour\n\nReal-world agents face uncertain environments, limited information and time."
    )


def test_spacing_check():
    from app.documents import bad_spacing

    assert bad_spacing("Manydifferentwordswereruntogetherwithoutspaces")
    assert not bad_spacing("Many different words were run together without spaces")


def scanned_page():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=480, height=140)
    page.insert_text((25, 75), "The budget meeting is on Friday.", fontsize=22)
    image = page.get_pixmap(matrix=pymupdf.Matrix(3, 3)).tobytes()
    scan = pymupdf.open()
    scan.new_page(width=480, height=140).insert_image(page.rect, stream=image)
    return scan.tobytes()


def test_scanned_pdf():
    import shutil

    from app.documents import read_document

    if not shutil.which("tesseract"):
        pytest.skip("Tesseract unavailable")
    assert "budget meeting" in read_document(scanned_page(), "PDF")[0][2]


def test_keyword_no_model(client, monkeypatch):
    upload(client)
    monkeypatch.setattr(
        answer, "answer", lambda *args: pytest.fail("Unexpected generation")
    )
    result = client.post(
        "/api/ask", json={"question": "budget", "mode": "keyword"}
    ).json()
    assert result["strategy"] == "keyword"
    assert result["mode"] == "keyword_matches"
    assert result["sources"][0]["ranks"] == {"keyword": 1}


def test_agent_evidence_validates_picks(monkeypatch):
    def fake(*a, **kw):
        return httpx.Response(
            200,
            request=httpx.Request("POST", "http://test"),
            json={"message": {"content": '{"picks":[1,2,999]}'}},
        )

    monkeypatch.setattr(httpx.Client, "post", fake)
    sources = [
        {"sender": "PDF", "body": "1.6 Project status\n\nDesign approved."},
        {"body": "Launch Friday."},
    ]
    assert answer.agent_evidence("status", sources, "test", "http://test") == [
        {"citation": 1, "answer": "Design approved."},
        {"citation": 2, "answer": "Launch Friday."},
    ]
