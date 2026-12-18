import pymupdf as fitz


class RedactionAnnotations:
    def __init__(self, document):
        self.document = document

    def apply(self, page_number, boxes):
        page = self.document.load_page(page_number)
        for bbox in boxes:
            page.add_redact_annot(fitz.Rect(bbox), fill=(0, 0, 0), cross_out=False)

        page.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_PIXELS,
            graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
            text=fitz.PDF_REDACT_TEXT_REMOVE,
        )
