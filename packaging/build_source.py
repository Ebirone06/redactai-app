"""Create an allowlisted RedactAI source archive and its SHA-256 checksum."""

import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
TOP_LEVEL = (
    "app.py", "config.py", "requirements.txt", "launch.py",
    "README.md", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "SECURITY-AUDIT.md",
    "CHANGELOG.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "SUPPORT.md",
)
TREES = ("config", "core", "learning", "ui", "scripts", "web", "tests", "installation", "licenses")
EXTENSIONS = {".py", ".txt", ".yaml", ".html", ".css", ".js", ".svg", ".woff2", ".md"}


def release_files():
    for name in TOP_LEVEL:
        path = ROOT / name
        if path.is_file() and not path.is_symlink():
            yield path
    for folder in TREES:
        for path in (ROOT / folder).rglob("*"):
            parts = path.relative_to(ROOT).parts
            if path.is_file() and path.suffix in EXTENSIONS and not any(part.startswith(".") or part == "__pycache__" for part in parts):
                if not any(parent.is_symlink() for parent in (path, *path.parents) if parent != ROOT):
                    yield path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    archive = args.output / "redactai-linux-source.zip"
    with ZipFile(archive, "w") as package:
        for file in sorted(release_files()):
            entry = ZipInfo("RedactAI/" + file.relative_to(ROOT).as_posix())
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, file.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(archive)


if __name__ == "__main__":
    main()
