import fitz

from core.detection.entity_cleaner import EntityCleaner
from core.redaction.export_pdf import PDFExporter
from core.redaction.redaction_engine import RedactionEngine


def test_export_removes_every_detected_occurrence(tmp_path):
    sensitive = "private@example.com"
    visible = "Keep this visible"
    output = tmp_path / "redacted.pdf"

    with fitz.open() as document:
        detections = []
        for page_number in range(2):
            page = document.new_page()
            page.insert_text((72, 72), sensitive)
            page.insert_text((72, 144), visible)
            detections.append({
                "entity": sensitive,
                "page": page_number,
                "bbox": tuple(page.search_for(sensitive)[0]),
                "decision": "AUTO_REDACT",
            })

        decisions = EntityCleaner().clean(detections)
        assert len(decisions) == 1
        PDFExporter(RedactionEngine(document).apply_redactions(decisions)).save(output)

    with fitz.open(output) as exported:
        for page in exported:
            assert page.get_text().strip() == visible
            assert not page.search_for(sensitive)
            assert any(drawing["fill"] == (0.0, 0.0, 0.0) for drawing in page.get_drawings())
            assert not list(page.annots())

        for xref in range(1, exported.xref_length()):
            if exported.xref_is_stream(xref):
                stream = exported.xref_stream(xref).lower()
                assert sensitive.encode() not in stream
                assert sensitive.encode().hex().encode() not in stream
