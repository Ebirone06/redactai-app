"""Install the existing RedactAI runtime into a project-local environment."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import venv


ROOT = Path(__file__).resolve().parents[1]
PYPI = "https://pypi.org/simple"
PIP_WHEEL = "pip-26.2-py3-none-any.whl"
PIP_WHEEL_URL = "https://files.pythonhosted.org/packages/62/36/a3aed958d60531cb442b7ab4596cda7b3621cfb916f8ae1d6769795c7dc1/" + PIP_WHEEL
PIP_WHEEL_SHA256 = "931c303696af6fa3417112103b1cad26890e5a07eccb5b99783700e33f2b8aad"


def install(interpreter, *options):
    subprocess.run(
        [str(interpreter), "-I", "-m", "pip", "--isolated", "install", *options],
        check=True, cwd=ROOT, env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
    )


def bootstrap_pip(interpreter):
    print("Installing the verified pip 26.2 wheel.", flush=True)
    with TemporaryDirectory(prefix="redactai-bootstrap-") as directory:
        with urlopen(PIP_WHEEL_URL, timeout=45) as response:
            data = response.read(4 * 1024 * 1024)
        if sha256(data).hexdigest() != PIP_WHEEL_SHA256:
            raise RuntimeError("The pip wheel failed SHA-256 verification.")
        wheel = Path(directory) / PIP_WHEEL
        wheel.write_bytes(data)
        install(interpreter, "--no-index", "--no-deps", str(wheel))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-model", action="store_true", help="Download the English spaCy model for name detection.")
    args = parser.parse_args()
    if not (3, 11) <= sys.version_info[:2] <= (3, 12):
        parser.error("Use Python 3.11–3.12. Linux x86-64 with Python 3.12 is the verified configuration.")

    environment = ROOT / ".venv"
    interpreter = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not interpreter.is_file():
        print(f"Creating the local environment at {environment}", flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)
    bootstrap_pip(interpreter)
    print("Installing project wheels from PyPI.", flush=True)
    install(interpreter, "--index-url", PYPI, "--only-binary=:all:", "-r", str(ROOT / "requirements.txt"))
    if args.with_model:
        print("Downloading the English spaCy model from its release distribution.", flush=True)
        install(interpreter, "--no-index", "--no-deps", "--require-hashes", "-r", str(ROOT / "installation" / "model-requirements.txt"))
    else:
        print("English name detection is available after setup with --with-model.")
    print(f'Launch RedactAI with "{interpreter}" "{ROOT / "launch.py"}"')


if __name__ == "__main__":
    main()
