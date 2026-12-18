from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import unicodedata

import pymupdf as fitz
import regex
import spacy

from core.detection.classifier import SensitiveClassifier, page_text
from core.redaction.redaction_engine import RedactionEngine


METADATA_FIELDS = ("title", "author", "subject", "keywords", "creator", "creationDate", "modDate", "trapped")
EXPORT_PRODUCER = f"RedactAI using PyMuPDF {fitz.VersionBind} and MuPDF {fitz.VersionFitz} (Artifex Software, Inc., AGPLv3)"
ARTIFEX_PRODUCER = re.compile(
    r"(?:PyMuPDF|MuPDF) [0-9]{1,3}(?:\.[0-9]{1,3}){1,3}(?: \(Artifex Software, Inc\.\))?"
)
TESSDATA_DIRECTORIES = (
    "/usr/share/tesseract-ocr/5/tessdata",
    "/usr/share/tessdata",
    "/usr/local/share/tessdata",
)

STRUCTURE_WARNINGS = {
    "embedded_files": "Embedded attachments are present. Choose attachment removal or review their contents separately.",
    "forms": "Interactive forms or hidden form values are present. Form appearance and field values require separate review.",
    "annotations": "Annotations or comments are present. These can be removed as a group.",
    "links": "Hyperlinks are present. Link destinations outside selected regions require separate review.",
    "scripts": "Embedded actions or JavaScript are present. They were inspected for presence only.",
    "layers": "Optional or hidden layers are present. Inactive layer content requires separate review.",
    "revisions": "Prior PDF revisions are present. The exported file is rewritten without incremental history.",
    "signatures": "This PDF contains digital signatures. Redaction and re-export invalidate existing signatures.",
    "bookmarks": "Bookmarks are present. The outline can be removed as a group.",
    "thumbnails": "Stored page thumbnails are present. These can be removed as a group.",
    "images": "Images are present. Detecting photographs, signatures, fingerprints, QR codes and barcodes requires visual review.",
    "invisible_text": "An invisible text layer was found. Embedded text is scanned, including ordinary OCR text layers.",
    "off_page": "The PDF has cropped or off-page content. Review areas beyond the displayed page separately.",
    "existing_redactions": "Existing unapplied redaction annotations are present. Review these separately from this scan.",
}

STRUCTURE_ENTITIES = {
    "PDF_ATTACHMENTS": "embedded_files",
    "PDF_ANNOTATIONS": "annotations",
    "PDF_LINKS": "links",
    "PDF_BOOKMARKS": "bookmarks",
    "PDF_THUMBNAILS": "thumbnails",
}

OBJECT_MARKERS = {
    "embedded_files": re.compile(r"/(?:EmbeddedFiles|EmbeddedFile|Filespec)(?=[\s/>\[])"),
    "forms": re.compile(r"/(?:AcroForm|XFA)(?=[\s/>\[])"),
    "scripts": re.compile(r"/(?:JavaScript|JS|AA|Launch)(?=[\s/>\[])"),
    "layers": re.compile(r"/(?:OCProperties|OCG|OCMD)(?=[\s/>\[])"),
    "signatures": re.compile(r"/(?:ByteRange|Sig)(?=[\s/>\[])"),
    "thumbnails": re.compile(r"/Thumb(?=[\s/>\[])"),
}


def ocr_directory():
    configured = os.getenv("TESSDATA_PREFIX")
    for path in (configured, *TESSDATA_DIRECTORIES):
        if path and Path(path, "eng.traineddata").is_file():
            return path
    try:
        discovered = fitz.get_tessdata()
    except (RuntimeError, OSError):
        return None
    return discovered if discovered and Path(discovered, "eng.traineddata").is_file() else None


def safe_artifex_producer(value):
    prior = value.split(" | ", 1)[0]
    return prior if ARTIFEX_PRODUCER.fullmatch(prior) else ""


def export_producer(value, *, clear_metadata):
    prior = safe_artifex_producer(value) if clear_metadata else value
    if not prior:
        return EXPORT_PRODUCER
    if prior == EXPORT_PRODUCER or prior.endswith(" | " + EXPORT_PRODUCER):
        return prior
    return prior + " | " + EXPORT_PRODUCER


def is_sanitized_producer(value):
    return value == EXPORT_PRODUCER or (
        bool(safe_artifex_producer(value))
        and value == safe_artifex_producer(value) + " | " + EXPORT_PRODUCER
    )


def open_pdf(content):
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except fitz.mupdf.FzErrorBase:
        raise ValueError("The PDF structure could not be opened") from None
    if doc.needs_pass or not doc.is_pdf or not len(doc):
        doc.close()
        raise ValueError("Upload a readable, unencrypted PDF with at least one page")
    return doc


def find_structures(doc):
    found = set()
    if doc.embfile_count():
        found.add("embedded_files")
    if doc.get_toc(simple=True):
        found.add("bookmarks")
    if re.search(r"/Prev\s+\d+", doc.pdf_trailer()) or doc.version_count > 1:
        found.add("revisions")
    for xref in range(1, doc.xref_length()):
        obj = doc.xref_object(xref, compressed=True)
        found.update(key for key, pattern in OBJECT_MARKERS.items() if pattern.search(obj))
    return found


def inspect_page(page, structures):
    if page.first_annot:
        structures.add("annotations")
        if any(annot.type[0] == fitz.PDF_ANNOT_REDACT for annot in page.annots()):
            structures.add("existing_redactions")
    if page.first_widget:
        structures.add("forms")
    if page.first_link:
        structures.add("links")
    if page.cropbox != page.mediabox:
        structures.add("off_page")
    if any(span["type"] == 3 or span["opacity"] == 0 for span in page.get_texttrace()):
        structures.add("invisible_text")
    if any(not fitz.Rect(box[:4]).intersects(page.rect * page.derotation_matrix) for box in page.get_text("blocks", clip=fitz.INFINITE_RECT())):
        structures.add("off_page")
    if page.get_image_info():
        structures.add("images")
        return True
    return False


def document_hits(doc, entities, risk_levels, structures):
    producer = doc.metadata.get("producer") or ""
    has_private_properties = any(doc.metadata.get(key) for key in METADATA_FIELDS) or (
        bool(producer) and not is_sanitized_producer(producer)
    )
    present = [
        ("DOCUMENT_METADATA", "metadata", "Document properties", has_private_properties),
        ("DOCUMENT_METADATA", "xmp", "XMP metadata", bool(doc.get_xml_metadata())),
    ]
    for key, target in STRUCTURE_ENTITIES.items():
        present.append((key, target, None, target in structures))
    hits = []
    for key, target, label, detected in present:
        entity = entities.get(key)
        if not detected or not entity or entity["risk_level"] not in risk_levels:
            continue
        hits.append({
            "entity": "", "type": key, "category": "META",
            "risk": entity["risk_level"], "confidence": 1, "method": entity["methods"][0],
            "profiles": entity.get("active_profiles", []), "page": None, "bbox": None,
            "locations": [], "suggested": False,
            "label": label or entity["display_name"], "target": target,
        })
    return hits


class ScanCancelled(Exception):
    pass


def scan_pdf(doc, entities, risk_levels, use_ocr, progress=None):
    warnings = set()
    structures = find_structures(doc)
    classifier = SensitiveClassifier(entities, risk_levels)
    tessdata = ocr_directory() if use_ocr else None
    if use_ocr and not tessdata:
        warnings.add("Local English OCR data is unavailable. Image-only text was skipped.")
    hits = []
    ocr_pages = 0
    for page in doc:
        if progress is not None:
            progress(page.number, len(doc))
        has_images = inspect_page(page, structures)
        hits.extend(classifier.detect(page, warnings=warnings))
        if has_images and tessdata:
            if page.rect.width * page.rect.height > 2_000_000:
                warnings.add("OCR was skipped on an oversized page.")
                continue
            try:
                ocr = page.get_textpage_ocr(language="eng", dpi=180, full=True, tessdata=tessdata)
                native = [fitz.Rect(hit["bbox"]) for hit in hits if hit["page"] == page.number]
                for hit in classifier.detect(page, ocr, warnings):
                    rect = fitz.Rect(hit["bbox"])
                    if not any((rect & box).get_area() > rect.get_area() * 0.5 for box in native):
                        hits.append(hit)
                ocr_pages += 1
            except (RuntimeError, ValueError, fitz.mupdf.FzErrorBase):
                warnings.add("OCR could not read at least one page. Review its images manually.")
    if "images" in structures and not use_ocr:
        warnings.add("OCR is off. Enable it to look for text in scanned pages and embedded images.")
    if "images" in structures and ocr_pages:
        warnings.add("OCR accuracy varies. Review image-based detections and any missed content visually.")
    if doc.is_repaired:
        warnings.add("The parser repaired the source PDF. Some damaged content may be unreadable.")
    hits.extend(document_hits(doc, entities, risk_levels, structures))
    if progress is not None:
        progress(len(doc), len(doc))
    return hits, sorted(warnings | {STRUCTURE_WARNINGS[key] for key in structures}), ocr_pages


def redact_pdf(source, accepted):
    targets = {hit["target"] for hit in accepted}
    with open_pdf(source) as doc:
        clear_metadata = "metadata" in targets
        producer = export_producer(doc.metadata.get("producer") or "", clear_metadata=clear_metadata)
        if clear_metadata:
            doc.set_metadata({})
        doc.set_metadata({"producer": producer})
        if "xmp" in targets:
            doc.del_xml_metadata()
        if "embedded_files" in targets:
            for name in doc.embfile_names():
                doc.embfile_del(name)
        if "bookmarks" in targets:
            doc.set_toc([])
        for page in doc:
            if "annotations" in targets:
                for annot in list(page.annots()):
                    page.delete_annot(annot)
            if "links" in targets:
                for link in page.get_links():
                    page.delete_link(link)
            if "thumbnails" in targets:
                doc.xref_set_key(page.xref, "Thumb", "null")
        decisions = [{**hit, "decision": "AUTO_REDACT"} for hit in accepted if hit["target"] == "region"]
        image_digests = set()
        boxes_by_page = defaultdict(list)
        for hit in decisions:
            for page, box in hit["locations"]:
                boxes_by_page[page].append(fitz.Rect(box))
        for page_number, boxes in boxes_by_page.items():
            page = doc[page_number]
            for image in page.get_image_info(hashes=True):
                if any(fitz.Rect(image["bbox"]).intersects(box) for box in boxes):
                    image_digests.add(image["digest"])
            # Pre-existing redact annotations can otherwise silently remove unrelated content.
            if "annotations" not in targets:
                for annot in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
                    page.delete_annot(annot)
        RedactionEngine(doc).apply_redactions(decisions)
        output = doc.tobytes(garbage=4, deflate=True, incremental=False, clean=True)
    return output, image_digests


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


# PDF names may encode individual bytes as #XX escapes.
_ACTUAL_TEXT_NAME = re.compile(
    rb"/" + b"".join(
        b"(?:" + bytes([byte]) + b"|(?i:#" + f"{byte:02x}".encode("ascii") + b"))"
        for byte in b"ActualText"
    ) + rb"(?=[\s/<>()\[\]{}%]|$)"
)


def has_unverified_alternate_text(doc, pages):
    # MuPDF 1.28.6 can leave PDF accessibility text behind after redaction.
    # Check property dictionaries and the content streams used by affected pages.
    if any(
        _ACTUAL_TEXT_NAME.search(doc.xref_object(xref, compressed=True).encode("utf-8"))
        for xref in range(1, doc.xref_length())
    ):
        return True
    streams = set()
    for number in pages:
        page = doc[number]
        streams.update(page.get_contents())
        streams.update(item[0] for item in page.get_xobjects())
    return any(_ACTUAL_TEXT_NAME.search(doc.xref_stream(xref) or b"") for xref in streams)


def verify_pdf(output, accepted, image_digests=()):
    targets = {hit["target"] for hit in accepted}
    findings = []
    checks = ["Reopened exported PDF and checked for incremental history"]
    with open_pdf(output) as doc:
        if doc.version_count != 1 or re.search(r"/Prev\s+\d+", doc.pdf_trailer()):
            findings.append("The output retains a previous revision.")
        if "metadata" in targets:
            checks.append("Checked cleared document properties and retained software attribution")
            if any(doc.metadata.get(field) for field in METADATA_FIELDS):
                findings.append("Document properties remain.")
            if not is_sanitized_producer(doc.metadata.get("producer") or ""):
                findings.append("Unexpected producer metadata remains or software attribution is missing.")
        if any(hit["target"] == "xmp" for hit in accepted):
            checks.append("Checked cleared XMP")
            if doc.get_xml_metadata():
                findings.append("XMP metadata remains.")
        if "embedded_files" in targets:
            checks.append("Checked embedded attachment removal")
            if doc.embfile_count() or "embedded_files" in find_structures(doc):
                findings.append("At least one attached file remains, including possible annotation attachments.")
        if "bookmarks" in targets:
            checks.append("Checked the document outline")
            if doc.get_toc():
                findings.append("Bookmarks remain.")
        for target, present in (
            ("annotations", lambda page: bool(page.first_annot)),
            ("links", lambda page: bool(page.first_link)),
            ("thumbnails", lambda page: doc.xref_get_key(page.xref, "Thumb")[0] != "null"),
        ):
            if target in targets:
                checks.append("Checked " + target + " removal")
                if any(present(page) for page in doc):
                    findings.append("Selected " + target + " remain.")
        if image_digests:
            checks.append("Checked image objects for original pixels from selected regions")
            for xref in range(1, doc.xref_length()):
                if doc.xref_get_key(xref, "Subtype") == ("name", "/Image"):
                    if fitz.Pixmap(doc, xref).digest in image_digests:
                        findings.append("An original image overlapping a redaction is still embedded or reused elsewhere.")
                        break
        region_hits = [hit for hit in accepted if hit["target"] == "region"]
        if region_hits:
            checks.append("Re-extracted text from accepted page regions")
        by_page = {}
        for hit in region_hits:
            for page_number, box in hit["locations"]:
                by_page.setdefault(page_number, []).append(box)
        if by_page:
            checks.append("Checked redacted pages for unverified PDF alternate text")
            if has_unverified_alternate_text(doc, by_page):
                findings.append("PDF alternate text remains and cannot be verified for this redaction.")
        for page_number, boxes in by_page.items():
            page = doc[page_number]
            text, glyph_boxes, _ = page_text(page)
            regions = [fitz.Rect(box) for box in boxes]
            centers = [
                ((glyph[0] + glyph[2]) / 2, (glyph[1] + glyph[3]) / 2)
                for char, glyph in zip(text, glyph_boxes) if glyph and not char.isspace()
            ]
            if any(region.contains(point) for region in regions for point in centers):
                findings.append("Text remains in an accepted region.")
                break
        image_hits = [hit for hit in region_hits if hit["method"].startswith("ocr+")]
        if image_hits:
            tessdata = ocr_directory()
            if not tessdata:
                findings.append("Local OCR data is unavailable for verifying image-based redactions.")
            else:
                checks.append("Re-ran local OCR on pages with accepted image-text detections")
                for page_number in {hit["page"] for hit in image_hits}:
                    page = doc[page_number]
                    try:
                        ocr = page.get_textpage_ocr(language="eng", dpi=180, full=True, tessdata=tessdata)
                    except (RuntimeError, ValueError, fitz.mupdf.FzErrorBase):
                        findings.append("OCR verification could not read an exported page.")
                        continue
                    for hit in image_hits:
                        if hit["page"] != page_number:
                            continue
                        for _, box in hit["locations"]:
                            target = fitz.Rect(box)
                            words = page.get_text("words", textpage=ocr)
                            overlapping = [word[4] for word in words if (fitz.Rect(word[:4]) & target).get_area() > fitz.Rect(word[:4]).get_area() * 0.25]
                            observed = re.sub(r"[^\w]", "", normalized(" ".join(overlapping)))
                            expected = re.findall(r"[^\W_]{3,}", normalized(hit["entity"]))
                            if observed and any(token in observed for token in expected):
                                findings.append("OCR still reads part of the selected value inside an accepted region.")

    configured_poppler = os.getenv("REDACTAI_PDFTOTEXT_PATH")
    poppler = Path(configured_poppler) if configured_poppler else None
    if poppler and poppler.is_absolute() and poppler.is_file() and region_hits:
        try:
            extracted = subprocess.run(
                [poppler, "-enc", "UTF-8", "-", "-"], input=output,
                capture_output=True, check=True, timeout=12,
            ).stdout.decode("utf-8", errors="replace")
            checks.append("Cross-checked exported text with Poppler")
            plain = normalized(extracted)
            if any(len(value := normalized(hit["entity"])) >= 5 and value in plain for hit in region_hits):
                checks.append("At least one selected value also appears in exported text outside the checked regions. Review remaining occurrences.")
        except (OSError, subprocess.SubprocessError):
            checks.append("Poppler text cross-check could not be completed.")
    elif region_hits:
        checks.append("Independent Poppler extraction was skipped because no trusted executable was configured.")
    return {"passed": not findings, "checks": checks, "findings": findings}


def audit_report(job, output, accepted, rejected, unresolved, verification):
    report = {
        "document_name": job.name,
        "processing_id": job.id,
        "processing_timestamp": datetime.now(timezone.utc).isoformat(),
        "selected_industry_profiles": job.profiles,
        "selected_sensitive_categories": job.categories,
        "total_pages_scanned": job.pages,
        "ocr_pages": job.ocr_pages,
        "total_sensitive_entities_detected": len(job.hits),
        "redacted_entity_count": len(accepted) if verification["passed"] else 0,
        "rejected_entity_count": rejected,
        "unresolved_entity_count": unresolved + (0 if verification["passed"] else len(accepted)),
        "category_statistics": dict(Counter(hit["category"] for hit in job.hits)),
        "risk_statistics": dict(Counter(hit["risk"] for hit in job.hits)),
        "detection_engine_versions": {"PyMuPDF": fitz.VersionBind},
        "redaction_policy_version": job.policy_version,
        "verification": verification,
        "original_sha256": sha256(job.source).hexdigest(),
        "redacted_sha256": sha256(output).hexdigest(),
        "processing_status": "verified" if verification["passed"] else "verification_failed",
        "unsupported_content_warnings": job.warnings,
    }
    report["detection_engine_versions"].update({"spaCy": spacy.__version__, "regex": regex.__version__})
    return report
