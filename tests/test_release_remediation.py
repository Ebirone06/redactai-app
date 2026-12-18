import pytest
import pymupdf

from core.pdf import processing


@pytest.mark.parametrize("with_data", [False, True])
def test_ocr_configuration_uses_supported_paths(monkeypatch, tmp_path, with_data):
    configured = tmp_path / "configured"
    configured.mkdir()
    discovered = tmp_path / "discovered"
    discovered.mkdir()
    if with_data:
        (discovered / "eng.traineddata").touch()
    monkeypatch.setenv("TESSDATA_PREFIX", str(configured))
    monkeypatch.setattr(processing, "TESSDATA_DIRECTORIES", ())
    monkeypatch.setattr(pymupdf, "get_tessdata", lambda: str(discovered))
    assert processing.ocr_directory() == (str(discovered) if with_data else None)

    (configured / "eng.traineddata").touch()
    assert processing.ocr_directory() == str(configured)


def test_missing_ocr_discovery_is_optional(monkeypatch):
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    monkeypatch.setattr(processing, "TESSDATA_DIRECTORIES", ())

    def not_installed():
        raise RuntimeError("No local OCR data")

    monkeypatch.setattr(pymupdf, "get_tessdata", not_installed)
    assert processing.ocr_directory() is None


@pytest.mark.parametrize(
    ("producer", "retained"),
    [
        ("MuPDF 1.27.0 (Artifex Software, Inc.)", True),
        ("MuPDF 1.27.0 for Fictional Employer", False),
        ("Fictional Intranet PDF Service", False),
    ],
)
def test_metadata_export_removes_private_values_and_retains_attribution(producer, retained):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((35, 50), "Public heading")
        doc.set_metadata({"author": "Fictional Staff Name", "subject": "Synthetic Internal Memo", "producer": producer})
        doc.set_xml_metadata("<metadata>Synthetic XMP record</metadata>")
        source = doc.tobytes()

    selections = [{"target": "metadata"}, {"target": "xmp"}]
    result, digests = processing.redact_pdf(source, selections)
    assert processing.verify_pdf(result, selections, digests)["passed"]

    with processing.open_pdf(result) as doc:
        assert "Public heading" in doc[0].get_text()
        assert not doc.get_xml_metadata()
        assert not any(doc.metadata[field] for field in processing.METADATA_FIELDS)
        expected = processing.EXPORT_PRODUCER
        assert doc.metadata["producer"] == (producer + " | " + expected if retained else expected)
        for xref in range(1, doc.xref_length()):
            obj = doc.xref_object(xref)
            assert "Fictional Staff Name" not in obj
            assert "Synthetic Internal Memo" not in obj
            if not retained:
                assert producer not in obj

        doc.set_metadata({"producer": "Fictional Producer inserted after redaction"})
        assert not processing.verify_pdf(doc.tobytes(), selections)["passed"]


def test_regular_export_keeps_unselected_metadata_and_adds_producer():
    with pymupdf.open() as doc:
        doc.new_page().insert_text((35, 50), "Public text")
        doc.set_metadata({"author": "Fictional Author", "producer": "Fictional Publisher"})
        source = doc.tobytes()
    output, _ = processing.redact_pdf(source, [])
    output_again, _ = processing.redact_pdf(output, [])
    with processing.open_pdf(output_again) as doc:
        assert doc.metadata["author"] == "Fictional Author"
        assert doc.metadata["producer"] == "Fictional Publisher | " + processing.EXPORT_PRODUCER


def test_export_verification_blocks_alternate_text_in_pdf_properties():
    with pymupdf.open() as doc:
        page = doc.new_page()
        _, reference = doc.xref_get_key(page.xref, "Resources")
        resources = int(reference.split()[0])
        doc.xref_set_key(resources, "Properties", "<< /Fixture << /ActualText (Fictional accessible label) >> >>")
        pdf = doc.tobytes()
    target = {"target": "region", "page": 0, "locations": [(0, (10, 10, 100, 60))], "entity": "", "method": "manual"}
    result = processing.verify_pdf(pdf, [target])
    assert not result["passed"]
    assert any("alternate text" in finding for finding in result["findings"])


def test_unconfigured_poppler_does_not_invoke_a_host_parser(monkeypatch):
    monkeypatch.delenv("REDACTAI_PDFTOTEXT_PATH", raising=False)

    def unexpected_process(*args, **kwargs):
        pytest.fail("The unconfigured Poppler executable must not run")

    monkeypatch.setattr(processing.subprocess, "run", unexpected_process)
    with pymupdf.open() as doc:
        doc.new_page()
        pdf = doc.tobytes()
    target = {"target": "region", "page": 0, "locations": [(0, (10, 10, 100, 60))], "entity": "", "method": "manual"}
    result = processing.verify_pdf(pdf, [target])
    assert result["passed"]
    assert any("Poppler extraction was skipped" in check for check in result["checks"])
