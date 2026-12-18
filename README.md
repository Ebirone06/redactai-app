# JesusPdf / RedactAI

JesusPdf scans PDFs locally, lets a reviewer choose redaction targets, and exports a new PDF and a JSON audit report.

The [official RedactAI website](https://ebirone06.github.io/redactai-website/) describes the project and workflow. RedactAI runs locally and its application source is licensed under AGPL-3.0-only.

Original project work uses the [GNU Affero General Public License v3.0 only](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES.md) for the scope and upstream terms. For participation, see [Contributing](CONTRIBUTING.md), [Support](SUPPORT.md), and the [security policy](SECURITY.md).

## Run locally

Use Python 3.11–3.12. Linux x86-64 with Python 3.12 is the verified platform. Start the local launcher from this directory.

```sh
python3.12 installation/setup.py --with-model
.venv/bin/python launch.py
```

Open [the upload page](http://127.0.0.1:8000/web/index.html). On Windows, activate the new environment with `.venv\Scripts\Activate.ps1`.

For optional English OCR, install Tesseract's English language data and set `TESSDATA_PREFIX` to the directory containing `eng.traineddata`. OCR runs in-process using PyMuPDF. Optional independent text verification uses a separately maintained Poppler executable. Set `REDACTAI_PDFTOTEXT_PATH` to its absolute path only after verifying that your vendor has applied the applicable security fixes. The app skips this optional check by default and still validates each export with its built-in checks. The upload page shows whether English OCR is available.

## Scan, review, and export

1. Select one or more PDFs. Choose industry profiles, universal categories, individual entities, or custom keyword and regex rules. The page displays the combined entity count. Custom profiles can be saved in the browser or imported and exported as JSON. Profile JSON contains the custom rule text you enter.
2. Configure risk levels, country rules, confidence, and individual review policies. The scan reports document and page progress. Cancellation takes effect between pages. Multiple files are queued in order and receive separate review links.
3. Review masked detections and read document warnings. Open a page to see the original and highlighted locations. Use the preview or coordinate fields to add or edit regions. Accept or reject each detection. Individual policy suggestions can be changed before export.
4. Prepare the PDF. Download the redacted PDF and JSON audit report when verification finishes. Use **Clear this document** to release the source, results, and export from the active session.

## Registry and policy

[`config/sensitive_entities.yaml`](config/sensitive_entities.yaml) contains the versioned catalog of 18 industry profiles, 19 categories, and 122 entity definitions. Profile and category selections resolve to one set of entity definitions. Rules can include shared patterns, context labels, country identifiers and checksums, English spaCy NER classes, keywords, and PDF structure checks. Some definitions detect a labeled reference, such as a photograph reference or a trade-secret label. A reference does not identify the corresponding image or infer the sensitivity of an arbitrary paragraph.

Review settings support L1–L4, scoped confidence thresholds, country rule selection, per-entity risk and action overrides, and contextual escalation. Version and review policies can be managed by an organization through saved or exported profiles. These settings support an organization's own rules for frameworks including HIPAA, GDPR, DPDP, PCI DSS, ISO 27001/27701, SOC 2, FERPA, GLBA, CCPA/CPRA, and RBI requirements. They provide no compliance certification. DICOM file processing is outside the PDF workflow.

The FastAPI endpoints retain the original upload, entities, redaction, and download routes. Upload without settings uses the baseline detection set. Review retains the boolean-array API for programmatic clients and adds structured decisions, manual regions, and document IDs. Programmatic clients must retain the session cookie between requests.

## PDF coverage and verification

Standard and invisible PDF text, including existing OCR layers, are scanned using character positions. Optional English OCR looks for text in raster pages and embedded images. Document properties and XMP are reviewed separately. Embedded attachments, annotations and comments, interactive links, bookmarks, and stored thumbnails can be removed as whole groups. Attachment contents are not opened.

The scan inventories other structures and shows warnings for forms and hidden values, signature data, inactive layers, embedded actions, revision history, and cropped content. It does not decode QR or barcodes, identify faces, handwriting or biometric imagery, analyze arbitrary confidential passages, parse attachment payloads, or enumerate content inside inactive layers or prior revisions. Review these structures separately. The app warns before re-exporting signed PDFs. Context rules and NER are English. OCR is English only; structured patterns and country checks can also work in multilingual PDFs.

Exports apply PDF redaction, clear accepted metadata or structure targets, and save a complete rewrite with garbage collection. The app opens the resulting PDF again and verifies accepted page regions and structure removals. It also checks overlapping original image objects, reruns OCR for accepted OCR detections, and reports whether a separately configured Poppler executable performed an independent text check. A reusable original image object or verification failure can block the PDF download. An unselected copy of a value elsewhere in the document may still appear in the audit findings as a warning. Verification covers accepted targets and the listed checks. If tagged PDF accessibility alternate text remains on or is referenced by a redacted page and the app cannot verify its removal, the export is blocked. Metadata clearing retains only RedactAI’s software attribution and a recognized Artifex producer notice when present. It clears arbitrary producer text, author names, and other document properties selected for redaction. XMP is a separate redaction target.

Audit reports contain the filename, settings summary, counts, engine and registry versions, warnings, verification results, and SHA-256 hashes. They omit raw detections and redaction text. The document filename is included, so use a neutral filename if it contains sensitive information.

## Local privacy and limits

Documents and results are scoped to browser-session cookies and stored in a bounded, in-memory cache. Inactive jobs expire after 30 minutes and may be evicted sooner under memory pressure. Uploads are limited to 32 MiB and 500 pages. The app keeps the original bytes during review, never writes to the original file, and does not send document content to external services. Interactive PDF scripts are not executed. Request access logs do not contain detected values.

Use this configuration on localhost with one server worker. A shared deployment needs authentication, TLS, worker isolation, resource limits, and a session-aware job store. The memory queue does not resume an interrupted scan after a restart. The desktop UI and learning database are independent of the web redaction workflow.

## Tests

```sh
python -m pytest -q -p no:cacheprovider
```

The OCR test runs when English language data is available. All test PDFs are synthetic.

## Install the Linux source distribution

RedactAI has a source ZIP and a loopback launcher. The launcher serves the existing web UI and API together and opens the local workspace in your default browser. The supported, verified installation target is Linux x86-64 with Python 3.12. Windows, macOS, and native installer packages have not been validated for this release.

1. Verify the archive with `sha256sum -c redactai-linux-source.zip.sha256`, then extract it and open a terminal inside `RedactAI`.
2. Run `python3.12 installation/setup.py --with-model`. Setup creates `.venv`, verifies the pip wheel, installs project wheels from PyPI, and verifies the optional English spaCy model against its pinned SHA-256. Omit `--with-model` if you want setup to skip that model. Configure local Tesseract English data separately for OCR when required.
3. Run `.venv/bin/python launch.py`. The launcher prints its URL, opens the browser, and selects a free loopback port when port 8000 is unavailable. Use `--no-browser` to open the printed URL yourself.
4. Stop the launcher with **Ctrl+C** in the launcher terminal. Updates can be installed in a fresh folder. To uninstall, stop the app and remove its extracted folder after saving your exports.

Installation requires internet access for dependencies and optional language data. The launcher binds to `127.0.0.1`, accepts that host only, and preserves the app's browser session and origin checks. This configuration is intended for a single computer. The source ZIP is unsigned and accompanied by a checksum for download integrity.

### Build and verify a package

```sh
python3 packaging/build_source.py
cd dist
sha256sum -c redactai-linux-source.zip.sha256
```

The packager includes application source and local setup files. It excludes uploads, exports, personal samples, databases, logs, local environments, and models. Validate the extracted archive with `.venv/bin/python -m pytest -q` and `.venv/bin/python installation/smoke.py`. The smoke test uses a synthetic PDF and exercises launch, port fallback, host/origin rejection, verification and export.

### Prepare the application GitHub repository

Create an empty repository with the approved visibility. Start it as private while ownership, source distribution and licensing decisions are being settled. Private repository release assets require access. A public source distribution needs explicit authorization and a public release repository with approved contents. The source ZIP contains the application's source code.

```sh
git init -b main
git add .github/workflows/release.yml .gitignore README.md app.py config.py requirements.txt launch.py config core installation learning packaging scripts tests ui web
git diff --cached --name-only
git commit -m "Prepare RedactAI local application distribution"
git remote add origin "$TOOL_REPOSITORY_URL"
git push -u origin main
git tag "$RELEASE_TAG"
git push origin "$RELEASE_TAG"
```

Set `TOOL_REPOSITORY_URL` and `RELEASE_TAG` to the authorized project repository URL and selected version tag. The tag build validates and uploads a workflow artifact. Run the workflow on that tag with **publish** enabled to create a draft release. Review the draft and asset checksums before publishing it. Configure the separate website's repository URL only when it points to a public distribution people can access.
