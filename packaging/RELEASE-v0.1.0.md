# RedactAI v0.1.0 — Initial Open-Source Release

RedactAI is a local-first PDF redaction application under GNU AGPL v3.0 only. It scans supported sensitive data across 18 industry profiles, lets you review automatic detections and add manual redactions, and exports a verified PDF with an optional JSON audit report.

- Uses Artifex PyMuPDF Lite 2.2 with MuPDF 1.28.6, including the fix for CVE-2026-3308.
- Supports optional local English OCR and verified download of the English spaCy model during setup.
- Clears selected PDF metadata while preserving recognized producer notices and software attribution.
- Blocks export when remaining PDF alternate text cannot be verified after region redaction.

## Install on Linux

Linux x86-64 with Python 3.12 is verified. Download the unsigned source ZIP and accompanying checksum to the same folder:

```sh
sha256sum -c redactai-linux-source.zip.sha256
unzip redactai-linux-source.zip
cd RedactAI
python3.12 installation/setup.py --with-model
.venv/bin/python launch.py
```

Setup downloads Python wheels. The `--with-model` option downloads the optional English name-detection model. Optional OCR requires local Tesseract language data. Review the exported PDF and verification report before sharing.

This is a source package. Native installers are unavailable, and Windows and macOS remain unverified. The package is unsigned, and its checksum is provided separately.
