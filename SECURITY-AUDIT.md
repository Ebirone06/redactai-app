# Security and dependency review

## Reviewed versions

| Component | Prior version | Release candidate |
| --- | --- | --- |
| PyMuPDF binding | PyMuPDF 1.24.9 | PyMuPDF Lite 2.2 from Artifex |
| Native PDF engine in the wheel | MuPDF 1.24.8 | MuPDF 1.28.6 |
| Installer | pip 25.0.1 from the test venv bootstrap | SHA-256-verified pip 26.2 before installing project wheels |
| Test runner | pytest 8.3.2 | pytest 9.0.3 |

CERT/CC identifies MuPDF through 1.27.0 as affected by [CVE-2026-3308](https://kb.cert.org/vuls/id/951662). Artifex [lists 1.28.0 as the fixed version](https://mupdf.com/releases/cve). The installed wheel reports MuPDF 1.28.6 and both upstream fix commits are in that release's history.

| Advisory | Component | Affected versions | Fixed version | Severity | Applicability to RedactAI |
| --- | --- | --- | --- | --- | --- |
| [CVE-2025-8869](https://github.com/advisories/GHSA-4xh5-x5gv-qwph) | pip | ≤25.2 | 25.3 | Medium | Installer fallback tar extraction. The bootstrap verifies a wheel and installs dependencies as wheels. |
| [CVE-2026-1703](https://github.com/advisories/GHSA-6vgw-5pg2-w6jp) | pip | <26.0 | 26.0 | Low | Installer path handling. The verified bootstrap updates pip before resolving dependencies. |
| [CVE-2026-3219](https://github.com/advisories/GHSA-58qw-9mgm-455v) | pip | ≤26.0.1 | 26.1 | Medium | Installer handling of archives with overlapping formats. The bootstrap uses patched pip. |
| [CVE-2026-6357](https://github.com/advisories/GHSA-jp4c-xjxw-mgf9) | pip | <26.1 | 26.1 | Medium | Installer trust boundary. Package installation uses isolated pip and the explicit PyPI index. |
| [CVE-2026-8643](https://github.com/advisories/GHSA-wf93-45jw-7689) | pip | <26.1.2 | 26.1.2 | Medium | Installer entry-point path traversal. The bootstrap uses patched pip. |
| [CVE-2026-13346](https://github.com/advisories/GHSA-qwm4-qh6w-59xr) | pip | <26.2.0 | 26.2.0 | Medium | Installer and index URL handling. The bootstrap verifies pip 26.2 before resolving project wheels. |
| [CVE-2025-71176](https://github.com/advisories/GHSA-6w46-j5rx-g56g) | pytest | <9.0.3 | 9.0.3 | Medium | Development and test temporary-directory handling. pytest 9.0.3 is pinned. |

## Runtime verification and scope

- Public PyMuPDF APIs are used for PDF and OCR. English language data stays optional and is selected with `TESSDATA_PREFIX` or documented local discovery.
- Metadata redaction clears the document information dictionary and then writes a truthful producer attribution. It retains a narrowly matched pre-existing MuPDF/PyMuPDF notice. Titles, authors, and free-form producer text are excluded when that redaction is selected. XMP metadata is a separate selectable target.
- Artifex [asks that producer and copyright information be preserved](https://pymupdf.io/licensing) and [recommends including AGPL details](https://artifex.com/licensing). The integrated app uses AGPL-3.0-only; upstream licenses and the bundled fonts' notices are preserved.
- The [MuPDF release notes](https://mupdf.com/releases/history) describe a fix for leftover accessibility alternate text in 1.28.7. The current upstream wheel still reports 1.28.6. RedactAI blocks verified export when alternate text remains in PDF property dictionaries or affected page streams after region redaction. Review the application's verification findings for these documents.
- The installer verifies the optional Explosion English model against a pinned SHA-256. The model is downloaded from the upstream release and is absent from PyPI's audit index.
- Poppler is supplied by the operating system and several [Poppler advisories](https://security-tracker.debian.org/tracker/source-package/poppler) affect older builds. The independent extractor is disabled by default. Operators can supply a trusted, patched executable via `REDACTAI_PDFTOTEXT_PATH`. Built-in output verification always runs.
- The source ZIP excludes OS executables, compiled dependencies, language data, model weights, and user data. Audit coverage for native components is tracked separately from the Python package inventory.
