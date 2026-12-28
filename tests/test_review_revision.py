"""Regression coverage for save, verification and delivery across review revisions."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event

import pymupdf
import pytest
from fastapi.testclient import TestClient

import app as application


def document():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 65), "Fictional first target")
        page.insert_text((50, 115), "Fictional second target")
        page.insert_text((50, 165), "Unrelated retained text")
        return doc.tobytes(no_new_id=True)


def selection(rows):
    return {"manual": [{"page": 0, "box": [45, y - 13, 210, y + 3]} for y in rows]}


def headers(revision):
    return {"X-Review-Revision": revision}


@pytest.fixture
def job():
    with TestClient(application.app) as client:
        uploaded = client.post("/upload", files={"file": ("fictional.pdf", document(), "application/pdf")},
                               data={"settings": '{"include":["EMAIL"]}'})
        uploaded.raise_for_status()
        query = {"job_id": uploaded.json()["id"]}
        try:
            yield client, query
        finally:
            client.delete("/document", params=query)


def read(client, query):
    return client.get("/review", params=query).json()


def save(client, query, revision, choices):
    response = client.put("/review", params=query, json=choices, headers=headers(revision))
    response.raise_for_status()
    return response.json()["revision"]


def verify(client, query, revision, choices):
    response = client.post("/redact", params=query, json=choices, headers=headers(revision))
    response.raise_for_status()
    return response.json()["verification_record"]


def test_accepted_browser_review_revokes_previous_pdf_and_audit(job):
    client, query = job
    legacy = client.post("/redact", params=query, json=selection([65]))
    legacy.raise_for_status()
    old_pdf = client.get("/download", params=query)
    assert old_pdf.status_code == 200
    with pymupdf.open(stream=old_pdf.content) as previous:
        assert "Fictional second target" in previous[0].get_text()

    initial = read(client, query)["revision"]
    revised = save(client, query, initial, selection([65, 115]))
    assert revised != initial
    for endpoint in ("/download", "/audit"):
        assert client.get(endpoint, params=query).status_code == 404
        assert client.get(endpoint, params={**query, "revision": initial}).status_code == 404
    unavailable = client.get("/verification", params=query).json()
    assert unavailable == {"state": "REVIEW_REQUIRED", "document_revision": revised,
                           "download_authorized": False, "artifact_sha256": None, "verification_id": None}
    assert client.post("/redact", params=query, json=selection([65])).status_code == 409

    record = verify(client, query, revised, selection([65, 115]))
    assert record["document_revision"] == revised
    current = {**query, "revision": revised, "attempt": record["verification_id"]}
    output = client.get("/download", params=current)
    assert sha256(output.content).hexdigest() == record["artifact_sha256"]
    assert client.get("/download", params=current).content == output.content
    with pymupdf.open(stream=output.content) as final:
        assert "Fictional" not in final[0].get_text()
        assert "Unrelated retained text" in final[0].get_text()
    assert client.get("/audit", params=current).json()["verification_record"] == record
    removed = save(client, query, revised, selection([115]))
    assert removed != revised
    assert client.get("/download", params=current).status_code == 404


def test_concurrent_tabs_cannot_overwrite_or_export_old_review(job):
    client, query = job
    old_revision = read(client, query)["revision"]
    current = save(client, query, old_revision, selection([65]))
    assert save(client, query, current, selection([65])) == current
    assert client.put("/review", params=query, json=selection([115]), headers=headers(old_revision)).status_code == 409
    assert client.post("/redact", params=query, json=selection([65]), headers=headers(old_revision)).status_code == 409
    assert client.post("/redact", params=query, json=selection([115]), headers=headers(current)).status_code == 409
    first = verify(client, query, current, selection([65]))
    assert read(client, query)["selection"]["manual"][0]["box"][1] == 52
    second = verify(client, query, current, selection([65]))
    old_link = {**query, "revision": current, "attempt": first["verification_id"]}
    assert client.get("/download", params=old_link).status_code == 404
    assert first["verification_id"] != second["verification_id"]
    assert client.delete("/document", params=query, headers=headers(old_revision)).status_code == 409


def test_late_verification_after_accepted_edit_cannot_publish(job, monkeypatch):
    client, query = job
    old = save(client, query, read(client, query)["revision"], selection([65]))
    started, release = Event(), Event()
    perform = application.perform_export

    def delayed(*args):
        started.set()
        assert release.wait(5)
        return perform(*args)

    monkeypatch.setattr(application, "perform_export", delayed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.post, "/redact", params=query, json=selection([65]), headers=headers(old))
        try:
            assert started.wait(5)
            current = save(client, query, old, selection([65, 115]))
            assert client.get("/download", params=query).status_code == 404
        finally:
            release.set()
        assert pending.result(timeout=10).status_code == 409
    assert client.get("/audit", params=query).status_code == 404
    assert client.get("/verification", params=query).json()["document_revision"] == current
    verify(client, query, current, selection([65, 115]))


def test_invalid_or_wrong_owner_update_cannot_change_current_authorization(job):
    client, query = job
    revision = save(client, query, read(client, query)["revision"], selection([65]))
    record = verify(client, query, revision, selection([65]))
    invalid = selection([65])
    invalid["manual"][0]["page"] = 999
    response = client.put("/review", params=query, json=invalid, headers=headers(revision))
    assert response.status_code == 422
    assert read(client, query)["revision"] == revision
    assert client.put("/review", params=query, json=selection([115])).status_code == 409
    with TestClient(application.app) as other:
        assert other.get("/review", params=query).status_code == 404
        assert other.put("/review", params=query, json=selection([115]), headers=headers(revision)).status_code == 404
    assert client.get("/verification", params=query).json() == record


def test_detection_change_revokes_and_reverifies_against_final_review():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 65), "first@example.test")
        page.insert_text((50, 115), "second@example.test")
        page.insert_text((50, 165), "Unrelated retained text")
        source = doc.tobytes(no_new_id=True)

    with TestClient(application.app) as client:
        upload = client.post("/upload", files={"file": ("synthetic.pdf", source, "application/pdf")},
                             data={"settings": '{"include":["EMAIL"]}'})
        upload.raise_for_status()
        query = {"job_id": upload.json()["id"]}
        try:
            hits = client.get("/entities", params=query).json()
            assert len(hits) == 2
            first = {"decisions": [{"id": item["id"], "status": "accepted" if i == 0 else "rejected"}
                                   for i, item in enumerate(hits)]}
            revision = save(client, query, read(client, query)["revision"], first)
            verify(client, query, revision, first)
            with pymupdf.open(stream=client.get("/download", params=query).content) as result:
                assert "second@example.test" in result[0].get_text()
            updated = {"decisions": [{**decision, "status": "accepted"} for decision in first["decisions"]]}
            current = save(client, query, revision, updated)
            assert client.get("/download", params=query).status_code == 404
            assert client.get("/audit", params=query).status_code == 404
            verified = verify(client, query, current, updated)
            pdf = client.get("/download", params=query).content
            assert sha256(pdf).hexdigest() == verified["artifact_sha256"]
            assert client.get("/audit", params=query).json()["redacted_sha256"] == verified["artifact_sha256"]
            with pymupdf.open(stream=pdf) as result:
                assert "@example.test" not in result[0].get_text()
                assert "Unrelated retained text" in result[0].get_text()
            assert application.jobs[query["job_id"]].source == source
        finally:
            client.delete("/document", params=query)


def test_failed_verification_or_replaced_bytes_do_not_authorize_download(job, monkeypatch):
    client, query = job
    chosen = selection([65])
    revision = save(client, query, read(client, query)["revision"], chosen)
    verified = verify(client, query, revision, chosen)
    application.jobs[query["job_id"]].output = document()
    assert client.get("/download", params=query).status_code == 404
    assert client.get("/audit", params=query).status_code == 404
    assert not client.get("/verification", params=query).json()["download_authorized"]
    assert verified["download_authorized"]

    run = application.verify_pdf
    def failed(*args):
        result = run(*args)
        return {**result, "passed": False, "findings": ["Synthetic verification hold"]}

    monkeypatch.setattr(application, "verify_pdf", failed)
    response = client.post("/redact", params=query, json=chosen, headers=headers(revision))
    assert response.status_code == 422
    assert client.get("/download", params=query).status_code == 404
    report = client.get("/audit", params=query).json()
    assert report["verification_record"]["state"] == "FAILED"
    assert not report["verification_record"]["download_authorized"]
