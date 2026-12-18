"""Exercise the launcher, origin protection and a synthetic PDF export."""

from pathlib import Path
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import pymupdf as fitz
import httpx


ROOT = Path(__file__).resolve().parents[1]
EMAIL = "verify@example.test"


def check_workspace(url):
    address = urlsplit(url)
    base_url = f"{address.scheme}://{address.netloc}"
    with httpx.Client(base_url=base_url, trust_env=False, timeout=10) as client:
        for _ in range(100):
            try:
                page = client.get(address.path)
                page.raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(.1)
        else:
            raise AssertionError("Launcher did not start")
        assert "Prepare your documents." in page.text
        assert client.get("/registry", headers={"Host": "external.example.test"}).status_code == 400
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((65, 75), "Email: " + EMAIL)
            page.insert_text((65, 115), "Fictional manual region")
            manual_box = tuple(page.search_for("Fictional manual region")[0])
            page.set_rotation(90)
            original = pdf.tobytes()
        files = {"file": ("synthetic.pdf", original, "application/pdf")}
        assert client.post("/upload", files=files, headers={"Origin": "https://unrelated.example.test"}).status_code == 403
        request = client.post("/upload", files=files, data={"settings": '{"include":["EMAIL"]}'})
        request.raise_for_status()
        job = {"job_id": request.json()["id"]}
        try:
            hits = client.get("/entities", params=job).json()
            assert len(hits) == 1 and hits[0]["type"] == "EMAIL"
            preview = client.get("/preview", params={**job, "page": 0})
            assert preview.headers["Content-Type"] == "image/png"
            assert preview.headers["X-Page-Rotation-Matrix"].split(",")[:2] == ["0.0", "1.0"]
            export = client.post("/redact", params=job, json={
                "decisions": [{"id": hits[0]["id"], "status": "accepted"}],
                "manual": [{"page": 0, "box": manual_box}],
            })
            export.raise_for_status()
            assert export.json()["verification"]["passed"]
            with fitz.open(stream=client.get("/download", params=job).content, filetype="pdf") as result:
                text = result[0].get_text()
                assert EMAIL not in text and "Fictional manual region" not in text and "Email:" in text
                assert result[0].rotation == 90
            assert client.get("/audit", params=job).json()["redacted_entity_count"] == 2
        finally:
            client.delete("/document", params=job).raise_for_status()


def main():
    messages = queue.Queue()
    # Hold the requested port while the launcher starts so fallback is exercised.
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "launch.py"), "--port", str(port), "--no-browser"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        try:
            def read_messages():
                for line in process.stdout:
                    messages.put(line)

            threading.Thread(target=read_messages, daemon=True).start()
            for _ in range(20):
                line = messages.get(timeout=20)
                if line.startswith("Open RedactAI at "):
                    url = line.removeprefix("Open RedactAI at ").strip()
                    assert urlsplit(url).port != port
                    check_workspace(url)
                    print("Launcher, port fallback, origin protection, redaction and audit passed.")
                    break
            else:
                raise AssertionError("Launcher did not announce its URL")
        finally:
            if process.poll() is None:
                if os.name == "posix":
                    process.send_signal(signal.SIGINT)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise


if __name__ == "__main__":
    main()
