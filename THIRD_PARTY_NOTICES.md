# Third-party notices and distribution review

The RedactAI project license applies to original project work. Dependencies, models, and bundled assets retain their own licenses.

| Component | Acquisition | License or review status |
| --- | --- | --- |
| Geist and Geist Mono | Bundled font files from the Geist package | SIL OFL 1.1. The bundled [upstream notice](web/fonts/OFL-Geist.txt) applies to both files. |
| PyMuPDF Lite 2.2 (MuPDF 1.28.6) | Unmodified upstream wheel obtained separately from PyPI | Uses Artifex's GNU AGPLv3 option. Upstream source is available from the [PyMuPDF Lite release](https://pypi.org/project/pymupdf-lite/2.2/) and [MuPDF release](https://github.com/ArtifexSoftware/mupdf/releases/tag/1.28.6). RedactAI records the actual software and license provenance in its PDF producer field and preserves recognized vendor notices during metadata clearing. |
| spaCy and `en_core_web_sm` 3.7.1 | Package installed by pip. Optional English model fetched from Explosion during setup. | MIT, as specified in the installed distributions. Both are obtained separately from the source archive. |
| Tesseract English data | Optional local installation, supplied separately by the user | The Tesseract project and its upstream `tessdata_fast` model set use Apache 2.0. Check the terms for any alternative language data. |
| Poppler | Optional system executable for independent PDF text verification | GPL-family terms with component-specific notices. Poppler is invoked as a separate executable and is acquired separately. |
| FastAPI, PyYAML, RapidFuzz, Dear PyGui, SQLAlchemy, pytest | Installed by pip | MIT license metadata in the installed distributions. |
| Uvicorn and HTTPX | Installed by pip | BSD-3-Clause. |
| python-multipart and regex | Installed by pip | Apache 2.0 license metadata in the installed distributions. |

The source package relies on upstream installers for Python packages. It excludes dependency wheels, model weights, OCR data, and OS executables. This inventory records the direct dependencies and redistributed font assets. The integrated application uses AGPL-3.0-only. Earlier Apache 2.0 grants remain governed by their original terms. The archive preserves the bundled fonts’ upstream copyright and OFL text.

Upstream references

- [PyMuPDF licensing](https://pymupdf.io/licensing)
- [spaCy English model release](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.7.1)
- [Tesseract language data license](https://github.com/tesseract-ocr/tessdata_fast/blob/main/LICENSE)
- [Poppler source notices](https://gitlab.freedesktop.org/poppler/poppler/-/blob/master/COPYING)
