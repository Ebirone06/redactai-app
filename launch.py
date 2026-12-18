"""Run the RedactAI workspace on a private loopback address."""

import argparse
import os
from pathlib import Path
import socket
import threading
import webbrowser


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def start_browser(server, address, stopped):
    while not stopped.wait(0.1):
        if server.started:
            webbrowser.open(address)
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="Preferred port, or 0 for an available port.")
    parser.add_argument("--no-browser", action="store_true", help="Print the URL and leave browser launch to the user.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("The port must be between 0 and 65535.")

    try:
        import uvicorn
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from app import app
    except ModuleNotFoundError as error:
        parser.exit(1, f"Missing runtime dependency ({error.name}). Run python3.12 installation/setup.py --with-model first.\n")

    os.chdir(ROOT)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind((HOST, args.port))
        except OSError as error:
            if args.port == 0:
                parser.exit(1, f"Unable to bind a loopback port: {error}\n")
            print(f"Port {args.port} is unavailable on loopback. Selecting a free port.", flush=True)
            try:
                listener.bind((HOST, 0))
            except OSError as fallback:
                parser.exit(1, f"Unable to bind a loopback port: {fallback}\n")
        port = listener.getsockname()[1]
        address = f"http://{HOST}:{port}/web/index.html?v=workspace"
        guarded = TrustedHostMiddleware(app, allowed_hosts=[HOST], www_redirect=False)
        server = uvicorn.Server(uvicorn.Config(
            guarded, host=HOST, port=port, proxy_headers=False, access_log=False,
            timeout_graceful_shutdown=10,
        ))
        stopped = threading.Event()
        print(f"Open RedactAI at {address}\nPress Ctrl+C in this terminal to stop RedactAI.", flush=True)
        if not args.no_browser:
            threading.Thread(target=start_browser, args=(server, address, stopped), daemon=True).start()
        try:
            server.run(sockets=[listener])
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
