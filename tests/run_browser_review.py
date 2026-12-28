"""Run the stale-review regression in a disposable local browser profile."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

import httpx
import pymupdf

def launch(cwd, port=0):
    process = subprocess.Popen([sys.executable, "-u", "launch.py", "--no-browser", "--port", str(port)],
                               cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for line in process.stdout:
            match = re.search(r"Open RedactAI at (http://127\.0\.0\.1:\d+)", line)
            if match:
                return process, match.group(1)
        raise RuntimeError("Launcher did not announce a loopback URL")
    except BaseException:
        stop(process)
        raise


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise


def check_pdf(path, *, stale):
    with pymupdf.open(path) as doc:
        contents = " ".join(page.get_text() for page in doc)
        assert "browser-fixture@example.test" not in contents
        assert ("Fictional sensitive code" in contents) is stale
        assert "Unrelated content" in contents


def main():
    mode = sys.argv[1]
    screenshots = sys.argv[2] if len(sys.argv) > 2 else ""
    browser_path = os.getenv("REDACTAI_TEST_BROWSER") or next(
        (path for name in ("brave-browser", "chromium", "google-chrome") if (path := shutil.which(name))), None
    )
    if not browser_path:
        raise RuntimeError("Set REDACTAI_TEST_BROWSER to a local Chromium-based browser executable")
    test_dir = Path(__file__).resolve().parent
    with TemporaryDirectory(prefix="redactai-browser-revision-") as path:
        scratch = Path(path)
        source = scratch / "browser-synthetic.pdf"
        with pymupdf.open() as doc:
            first = doc.new_page(width=400, height=320)
            first.insert_text((50, 65), "Email: browser-fixture@example.test")
            target = doc.new_page(width=400, height=320) if mode == "default" else doc[0]
            target.insert_text((50, 115), "Fictional sensitive code")
            target.insert_text((50, 165), "Unrelated content")
            doc.save(source, no_new_id=True)

        launcher, origin = launch(Path.cwd())
        profile = scratch / "browser"
        output = scratch / "verified.pdf"
        try:
            with httpx.Client(base_url=origin, trust_env=False, timeout=2) as readiness:
                for _ in range(60):
                    try:
                        readiness.get("/registry").raise_for_status()
                        break
                    except httpx.ConnectError:
                        sleep(.1)
                else:
                    raise RuntimeError("Launcher did not accept a loopback request")
            browser = subprocess.Popen([
                browser_path, "--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                "--disable-background-networking", "--disable-component-update", "--no-first-run",
                "--no-default-browser-check", "--remote-debugging-port=0", "--window-size=1440,1050",
                "--remote-debugging-address=127.0.0.1", f"--user-data-dir={profile}", "about:blank",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                portfile = profile / "DevToolsActivePort"
                for _ in range(120):
                    if portfile.exists():
                        break
                    if browser.poll() is not None:
                        raise RuntimeError("Browser terminated before opening the test page")
                    sleep(.1)
                port = portfile.read_text().splitlines()[0]
                raw = subprocess.check_output(["node", str(test_dir / "browser_review.js"), port,
                                               origin, str(source), str(output), mode, screenshots], timeout=120)
            finally:
                os.killpg(browser.pid, signal.SIGTERM)
                browser.wait(timeout=15)
            result = json.loads(raw)
            check_pdf(output, stale=mode == "baseline")
        finally:
            stop(launcher)

        if mode == "baseline":
            print(json.dumps(result, indent=2), flush=True)
            assert result["afterEdit"] == 404, "M01-006B-D01: the pre-edit artifact remained downloadable"
            return

        old_job = result.pop("restart_job")
        cookie = result.pop("restart_cookie")
        relaunched, restarted_url = launch(Path.cwd())
        try:
            with httpx.Client(base_url=restarted_url, trust_env=False, timeout=2) as client:
                client.cookies.set(cookie["name"], cookie["value"])
                for _ in range(60):
                    try:
                        response = client.get("/download", params={"job_id": old_job})
                        break
                    except httpx.ConnectError:
                        sleep(.1)
                else:
                    raise RuntimeError("Restarted launcher did not accept a local request")
                assert response.status_code == 404
                result["post_restart_download_http"] = response.status_code
        finally:
            stop(relaunched)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
