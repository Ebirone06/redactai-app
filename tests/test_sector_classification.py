import fitz
import pytest

from core.detection.classifier import SensitiveClassifier, validate
from core.detection.registry import EntityRegistry, ScanOptions
from core.pdf.processing import ocr_directory, open_pdf, redact_pdf, scan_pdf, verify_pdf


registry = EntityRegistry()


def make_pdf(lines, author=None, invisible=False):
    with fitz.open() as doc:
        page = doc.new_page(width=500, height=350)
        for index, line in enumerate(lines):
            page.insert_text((45, 35 + index * 26), line, fontsize=13, render_mode=3 if invisible else 0)
        if author:
            doc.set_metadata({"author": author})
        return doc.tobytes()


@pytest.mark.parametrize(("profile", "line", "entity"), [
    ("healthcare_medical", "MRN: TEST-105-A", "MRN"),
    ("banking_finance", "Bank account: 234567891234", "BANK_ACCOUNT"),
    ("technology_software", "Api key: fake-local-secret", "API_KEY"),
    ("legal_judiciary", "Case number: TEST-2024-A", "CASE_ID"),
    ("government_public", "Passport number: SAMPLE123", "PASSPORT"),
    ("corporate_business", "Board minutes: internal test excerpt", "BOARD_RECORD"),
    ("human_resources", "Employee ID: STAFF-TEST-A", "EMPLOYEE_ID"),
    ("education_academic", "Roll number: CLASS-TEST-A", "STUDENT_ID"),
    ("insurance", "Claim ID: SIMULATED-CLAIM", "POLICY_CLAIM_ID"),
    ("defence_security", "Security clearance: exercise record", "DEFENCE_RECORD"),
    ("research_pharmaceuticals", "Participant ID: STUDY-TEST", "TRIAL_PARTICIPANT"),
    ("retail_ecommerce", "Order ID: ORDER-TEST", "ORDER_LOYALTY"),
    ("real_estate_construction", "Property valuation: fictional estimate", "PROPERTY_RECORD"),
    ("telecommunications", "ICCID: 123456789", "SIM_ID"),
    ("manufacturing_industrial", "CAD design: synthetic drawing", "INDUSTRIAL_DESIGN"),
    ("travel_hospitality", "Booking reference: FLIGHT-TEST", "TRAVEL_RECORD"),
    ("biometrics_identity", "Biometric template: fictional token", "BIOMETRIC_TEMPLATE"),
    ("media_journalism", "Whistleblower identity: Fictional Contact", "MEDIA_SOURCE"),
])
def test_sector_context(profile, line, entity):
    classifier = SensitiveClassifier(registry.select(ScanOptions(profiles=[profile])), {"L1", "L2", "L3", "L4"})
    with open_pdf(make_pdf([line])) as doc:
        hits = classifier.detect(doc[0])
    assert any(hit["type"] == entity and profile in hit["profiles"] for hit in hits)


def test_category_catalog_and_multi_selection():
    assert len(registry.profiles) == 18
    assert set(registry.categories) == set("PII PHI FIN PCI GOV AUTH BIO GEN IP CBI LEG EDU LOC NET COM SPI CHD CLS META".split())
    assert {entity["category"] for entity in registry.entities.values()} == set(registry.categories)
    options = ScanOptions(profiles=["government_public", "healthcare_medical"], exclude=["EMAIL"])
    configured = registry.select(options)
    assert configured["IN_AADHAAR_NUMBER"]["active_profiles"] == ["government_public", "healthcare_medical"]
    assert "EMAIL" not in configured
    assert list(configured).count("IN_AADHAAR_NUMBER") == 1


def test_checksums_and_false_positives():
    assert validate("luhn", "4111 1111 1111 1111")
    assert not validate("luhn", "4111 1111 1111 1112")
    assert validate("iban", "GB82 WEST 1234 5698 7654 32")
    assert not validate("iban", "GB81 WEST 1234 5698 7654 32")
    assert validate("aadhaar", "2345 6789 0124")
    assert not validate("aadhaar", "2345 6789 0123")
    configured = registry.select(ScanOptions(include=["CARD_NUMBER", "IN_AADHAAR_NUMBER"], countries=["US"]))
    assert "IN_AADHAAR_NUMBER" not in configured
    classifier = SensitiveClassifier(configured, {"L2", "L3", "L4"})
    with open_pdf(make_pdf(["4111 1111 1111 1112"])) as doc:
        assert classifier.detect(doc[0]) == []


def test_custom_rule_risk_and_threshold():
    options = ScanOptions.model_validate({
        "include": ["EMAIL"],
        "overrides": {"EMAIL": {"risk": "L4", "min_confidence": 0.99}},
        "custom": [{
            "id": "CUSTOM_REFERENCE", "name": "Test reference", "category": "CBI",
            "method": "regex", "pattern": r"SAMPLE-\d+",
        }],
    })
    with open_pdf(make_pdf(["Confidential: SAMPLE-42", "private@example.test"])) as doc:
        hits = SensitiveClassifier(registry.select(options), {"L2", "L3", "L4"}).detect(doc[0])
    assert [(hit["type"], hit["risk"], hit["method"]) for hit in hits] == [("CUSTOM_REFERENCE", "L3", "custom_regex")]
    assert hits[0]["confidence"] >= options.min_confidence


def test_hidden_text_and_metadata_permanent_removal():
    with open_pdf(make_pdf(["email: hidden@example.test"], author="Fictional Author", invisible=True)) as doc:
        doc.set_xml_metadata("<metadata>Fictional XMP value</metadata>")
        doc.embfile_add("example.txt", b"Fictional attachment")
        doc[0].add_text_annot((40, 70), "Fictional comment")
        doc.set_toc([[1, "Fictional bookmark", 1]])
        source = doc.tobytes()
    options = ScanOptions(categories=["META"], include=["EMAIL"])
    with open_pdf(source) as doc:
        hits, warnings, _ = scan_pdf(doc, registry.select(options), {"L1", "L2", "L3", "L4"}, False)
    assert {hit["target"] for hit in hits} == {"region", "metadata", "xmp", "embedded_files", "annotations", "bookmarks"}
    assert any("invisible text" in warning for warning in warnings)
    output, digests = redact_pdf(source, hits)
    assert verify_pdf(output, hits, digests)["passed"]
    with open_pdf(output) as doc:
        assert "hidden@example.test" not in doc[0].get_text()
        assert not (doc.metadata.get("author") or doc.get_xml_metadata() or doc.embfile_count() or doc.get_toc())


def raster_pdf(reuse=False):
    with open_pdf(make_pdf(["MRN: TEST-123456", "Keep this visible"])) as doc:
        pixmap = doc[0].get_pixmap(matrix=fitz.Matrix(2, 2))
        with fitz.open() as scanned:
            page = scanned.new_page(width=500, height=350)
            image = page.insert_image(page.rect, pixmap=pixmap)
            if reuse:
                page = scanned.new_page(width=500, height=350)
                page.insert_image(page.rect, xref=image)
            return scanned.tobytes()


@pytest.mark.skipif(not ocr_directory(), reason="Local English OCR data unavailable")
def test_raster_ocr_and_export():
    source = raster_pdf()
    with open_pdf(source) as doc:
        hits, _, scanned = scan_pdf(doc, registry.select(ScanOptions(include=["MRN"])), {"L3"}, True)
    assert scanned == 1
    assert [(hit["method"], hit["entity"]) for hit in hits] == [("ocr+context", "TEST-123456")]
    output, digests = redact_pdf(source, hits)
    assert verify_pdf(output, hits, digests)["passed"]
    with open_pdf(output) as doc:
        page = doc[0]
        ocr = page.get_textpage_ocr(dpi=175, full=True, language="eng", tessdata=ocr_directory())
        extracted = page.get_text(textpage=ocr)
        assert "123456" not in extracted and "Keep this visible" in extracted


def test_shared_source_image_prevents_verified_export():
    source = raster_pdf(reuse=True)
    target = {
        "page": 0, "bbox": (75, 15, 200, 55), "locations": [(0, (75, 15, 200, 55))],
        "entity": "", "method": "manual", "target": "region",
    }
    output, digests = redact_pdf(source, [target])
    result = verify_pdf(output, [target], digests)
    assert not result["passed"]
    assert any("reused" in message for message in result["findings"])


def test_named_entity_and_context_share_one_review_row():
    options = ScanOptions(profiles=["healthcare_medical", "human_resources"])
    classifier = SensitiveClassifier(registry.select(options), set(options.risk_levels))
    with open_pdf(make_pdf(["Patient name: Sample Person"])) as doc:
        hits = classifier.detect(doc[0])
    assert [(hit["type"], hit["entity"]) for hit in hits] == [("PATIENT_NAME", "Sample Person")]


def test_different_text_spans_with_the_same_region_share_one_review_row():
    options = ScanOptions(profiles=["healthcare_medical", "human_resources"])
    classifier = SensitiveClassifier(registry.select(options), set(options.risk_levels))
    with fitz.open() as doc:
        page = doc.new_page(width=480, height=260)
        page.insert_text((42, 44), "Synthetic healthcare record", fontsize=20)
        page.insert_text((42, 86), "Patient name: Sample Person", fontsize=12)
        page.insert_text((42, 112), "MRN: TEST-112233", fontsize=12)
        page.insert_text((42, 160), "Document administration notes remain available.", fontsize=12)
        hits = classifier.detect(page)
    assert [hit["type"] for hit in hits] == ["PATIENT_NAME", "MRN"]


def test_resume_contact_heading_and_repeated_name_are_redacted():
    options = ScanOptions(profiles=["human_resources"], categories=["PII"])
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((80, 45), "SAMUEL BROOKS", fontsize=24)
        page.insert_text((80, 74), "sample@example.test", fontsize=10)
        page.insert_text((80, 145), "Professional experience stays visible.", fontsize=11)
        page.insert_text((80, 780), "Samuel Brooks", fontsize=9)
        source = doc.tobytes()
    with open_pdf(source) as doc:
        hits, _, _ = scan_pdf(doc, registry.select(options), set(options.risk_levels), False)
    heading = next(hit for hit in hits if hit["method"] == "header_context")
    assert len(heading["locations"]) == 2
    selected = [heading, next(hit for hit in hits if hit["type"] == "EMAIL")]
    output, digests = redact_pdf(source, selected)
    assert verify_pdf(output, selected, digests)["passed"]
    with open_pdf(output) as doc:
        text = doc[0].get_text().casefold()
        assert "samuel brooks" not in text
        assert "sample@example.test" not in text
        assert "professional experience stays visible." in text
