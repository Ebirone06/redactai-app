from collections import defaultdict

from core.redaction.overlay_manager import RedactionAnnotations


class RedactionEngine:
    def __init__(self, document):
        self.document = document
        self.annotations = RedactionAnnotations(document)

    def apply_redactions(self, decisions):
        boxes_by_page = defaultdict(set)
        for entity in decisions:
            if entity["decision"] != "AUTO_REDACT":
                continue
            locations = entity.get("locations", [(entity["page"], entity["bbox"])])
            for page_number, bbox in locations:
                boxes_by_page[page_number].add(tuple(bbox))

        for page_number, boxes in boxes_by_page.items():
            self.annotations.apply(page_number, sorted(boxes))

        return self.document
