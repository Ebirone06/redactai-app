import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import fitz
from fastapi.testclient import TestClient

import app as application
from app import app


def sample(text="MRN: SAMPLE-010", *, encrypted=False):
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 50), text)
        page.insert_text((50, 90), "Text to preserve")
        keywords = {"encryption": fitz.PDF_ENCRYPT_AES_256, "owner_pw": "owner-test", "user_pw": "reader-test"} if encrypted else {}
        return doc.tobytes(**keywords)


def upload(client, pdf, options=None, scan_id=None):
    data = {}
    if options is not None:
        data["settings"] = json.dumps(options)
    if scan_id is not None:
        data["scan_id"] = scan_id
    return client.post("/upload", data=data, files={"file": ("synthetic.pdf", pdf, "application/pdf")})


def test_batch_session_isolation_and_audit():
    with TestClient(app) as owner, TestClient(app) as other:
        owner.get("/session")
        pdf = sample()
        first = upload(owner, pdf, {"profiles": ["healthcare_medical", "human_resources"]})
        second = upload(owner, sample("MRN: SAMPLE-020"), {"include": ["MRN"]})
        assert first.status_code == second.status_code == 200
        first_query = {"job_id": first.json()["id"]}
        second_query = {"job_id": second.json()["id"]}
        assert first_query != second_query
        assert owner.get("/download", params=first_query).status_code == 404
        assert other.get("/entities", params=first_query).status_code == 404
        assert other.get("/preview", params={**first_query, "page": 0}).status_code == 404

        hits = owner.get("/entities", params=first_query).json()
        assert len(hits) == 1 and hits[0]["type"] == "MRN"
        assert "SAMPLE-010" not in json.dumps(hits)
        assert owner.get("/preview", params={**first_query, "page": 0}).headers["content-type"] == "image/png"
        assert owner.post("/redact", params=first_query, json={"decisions": []}).status_code == 422

        result = owner.post("/redact", params=first_query, json={"decisions": [{"id": hits[0]["id"], "status": "accepted"}]})
        assert result.status_code == 200, result.json()
        assert result.json()["verification"]["passed"]
        assert owner.get("/download", params=second_query).status_code == 404
        download = owner.get("/download", params=first_query)
        assert download.headers["cache-control"] == "no-store"
        with fitz.open(stream=download.content, filetype="pdf") as exported:
            assert "SAMPLE-010" not in exported[0].get_text()
            assert "MRN:" in exported[0].get_text() and "Text to preserve" in exported[0].get_text()
        report = owner.get("/audit", params=first_query)
        audit = report.json()
        assert "SAMPLE-010" not in report.text
        assert audit["redacted_entity_count"] == 1
        assert audit["category_statistics"] == {"PHI": 1}
        assert re.fullmatch("[0-9a-f]{64}", audit["redacted_sha256"])
        assert audit["original_sha256"] != audit["redacted_sha256"]
        assert other.get("/audit", params=first_query).status_code == 404
        assert owner.delete("/document", params=first_query).status_code == 204
        assert owner.get("/download", params=first_query).status_code == 404


def test_manual_region_and_legacy_boolean_payload():
    source = sample("Select this test line")
    with fitz.open(stream=source, filetype="pdf") as doc:
        rect = tuple(doc[0].search_for("Select this test line")[0])
    with TestClient(app) as client:
        response = upload(client, source, {})
        assert response.status_code == 200
        params = {"job_id": response.json()["id"]}
        export = client.post("/redact", params=params, json={"manual": [{"page": 0, "box": rect}]})
        assert export.status_code == 200, export.json()
        with fitz.open(stream=client.get("/download", params=params).content, filetype="pdf") as output:
            assert "Select this test line" not in output[0].get_text()
        assert client.post("/redact", params=params, json=[]).status_code == 200
        with fitz.open(stream=client.get("/download", params=params).content, filetype="pdf") as output:
            assert "Select this test line" in output[0].get_text()


def test_malformed_encrypted_and_cross_origin_are_rejected():
    with TestClient(app) as client:
        assert upload(client, b"%PDF-1.7\nmalformed data").status_code == 422
        assert upload(client, sample(encrypted=True)).status_code == 422
        assert upload(client, sample(), {"profiles": ["unknown"]}).status_code == 422
        assert client.post("/upload", headers={"Origin": "https://unrelated.test"},
                           files={"file": ("synthetic.pdf", sample(), "application/pdf")}).status_code == 403


def test_progress_cancellation(monkeypatch):
    def cancellable_scan(_doc, _entities, _risks, _ocr, progress):
        for _ in range(100):
            progress(1, 10)
            time.sleep(0.02)
        return [], [], 0

    monkeypatch.setattr(application, "scan_pdf", cancellable_scan)
    scan_id = "example_scan_progress_1234"
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as sender:
        owner = client.get("/session").cookies.get("jesuspdf_session")
        assert owner
        with TestClient(app) as other:
            pending = sender.submit(upload, client, sample(), {}, scan_id)
            for _ in range(100):
                status = client.get("/scan/" + scan_id)
                if status.status_code == 200 and status.json()["completed"] == 1:
                    break
                time.sleep(0.02)
            else:
                raise AssertionError("The scan did not report progress")
            assert other.delete("/scan/" + scan_id).status_code == 404
            assert client.delete("/scan/" + scan_id).status_code == 204
            assert pending.result(timeout=3).status_code == 409
            assert client.get("/scan/" + scan_id).status_code == 404
