from collections import defaultdict
from functools import lru_cache
from ipaddress import ip_address

import pymupdf as fitz
import regex

from core.detection.nlp_engine import NLPEngine


@lru_cache(maxsize=1)
def get_language_model():
    return NLPEngine().nlp


_VERHOEFF = (
    "0123456789", "1234067895", "2340178956", "3401289567", "4012395678",
    "5987604321", "6598710432", "7659821043", "8765932104", "9876543210",
)
_PERMUTATIONS = (
    "0123456789", "1576283094", "5803796142", "8916043527",
    "9453126870", "4286573901", "2793806415", "7046913258",
)


def validate(method, value):
    if not method:
        return True
    digits = regex.sub(r"\D", "", value)
    compact = regex.sub(r"\s+", "", value).upper()
    if method == "phone":
        return 7 <= len(digits) <= 15 and regex.fullmatch(r"[\d+(). -]+", value) is not None
    if method == "luhn":
        if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
            return False
        numbers = [int(digit) * (1 + index % 2) for index, digit in enumerate(reversed(digits))]
        return sum(number - 9 if number > 9 else number for number in numbers) % 10 == 0
    if method == "aadhaar":
        checksum = 0
        for index, digit in enumerate(reversed(digits)):
            checksum = int(_VERHOEFF[checksum][int(_PERMUTATIONS[index % 8][int(digit)])])
        return len(digits) == 12 and digits[0] in "23456789" and checksum == 0
    if method == "iban":
        if regex.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", compact) is None:
            return False
        reordered = compact[4:] + compact[:4]
        return int("".join(str(ord(c) - 55) if c.isalpha() else c for c in reordered)) % 97 == 1
    if method == "swift":
        return regex.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", compact) is not None
    if method == "upi":
        return regex.fullmatch(r"[\w.-]{2,256}@[a-zA-Z0-9]{2,64}", value) is not None
    if method == "ip":
        try:
            ip_address(value)
            return True
        except ValueError:
            return False
    raise ValueError(f"Unknown validation method: {method}")


def page_text(page, textpage=None):
    """Return page text with character geometry and line numbers."""
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    kwargs = {"textpage": textpage} if textpage is not None else {"flags": flags, "clip": fitz.INFINITE_RECT()}
    chars, boxes, lines = [], [], []
    line_number = 0
    for block in page.get_text("rawdict", **kwargs)["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                for char in span["chars"]:
                    for character in char["c"]:
                        chars.append(character)
                        boxes.append(char["bbox"])
                        lines.append(line_number)
            chars.append("\n")
            boxes.append(None)
            lines.append(line_number)
            line_number += 1
    return "".join(chars), boxes, lines


def match_rectangles(start, end, boxes, lines):
    rectangles = {}
    for box, line in zip(boxes[start:end], lines[start:end]):
        if box is not None:
            rect = fitz.Rect(box)
            if line in rectangles:
                rectangles[line] |= rect
            else:
                rectangles[line] = rect
    return [tuple(rect) for rect in rectangles.values() if not rect.is_empty]


def context_pattern(labels):
    choices = "|".join(regex.escape(label) for label in sorted(labels, key=len, reverse=True))
    return regex.compile(
        rf"(?im)(?<!\w)(?:{choices})[ \t]*(?:[:=]|[ \t]+[-–])[ \t]*([^\n;]+)"
    )


class SensitiveClassifier:
    def __init__(self, entities, risk_levels):
        self.entities = entities
        self.risk_levels = risk_levels
        self.patterns = []
        self.ner = defaultdict(list)
        for entity in entities.values():
            self.configure_entity(entity)

    def configure_entity(self, entity):
        entity_id = entity["id"]
        for pattern in entity.get("patterns", []):
            self.patterns.append((entity_id, "custom_regex" if "custom" in entity["methods"] else "regex", regex.compile(pattern), 0, 0.91))
        labels = entity.get("labels")
        if labels:
            self.patterns.append((entity_id, "context", context_pattern(labels), 1, 0.87))
        keywords = entity.get("keywords")
        if keywords:
            terms = "|".join(regex.escape(key) for key in sorted(keywords, key=len, reverse=True))
            self.patterns.append((entity_id, "dictionary", regex.compile(rf"(?i)(?<!\w)(?:{terms})(?!\w)"), 0, 0.75))
        for label in entity.get("ner", []):
            self.ner[label].append(entity_id)

    def detect(self, page, textpage=None, warnings=None):
        text, boxes, lines = page_text(page, textpage)
        if not text.strip():
            return []
        candidates = []
        label_spans = set()
        for entity_id, method, pattern, group, confidence in self.patterns:
            try:
                for match in pattern.finditer(text, timeout=0.08):
                    start, end = match.span(group)
                    if group:
                        label_spans.add((match.start(), start))
                    self.add_candidate(candidates, text, start, end, entity_id, method, confidence)
            except TimeoutError:
                if warnings is not None:
                    warnings.add("A detection pattern timed out on at least one page.")
        if self.ner:
            try:
                nlp = get_language_model()
            except OSError:
                if warnings is not None:
                    warnings.add("The English spaCy model is unavailable. Named-entity detection was skipped.")
            else:
                known_labels = sorted(label_spans)
                for offset in range(0, len(text), nlp.max_length - 1):
                    for match in nlp(text[offset:offset + nlp.max_length - 1]).ents:
                        start, end = offset + match.start_char, offset + match.end_char
                        for left, right in known_labels:
                            if left >= end:
                                break
                            if start < left:
                                end = left
                                break
                            if start < right:
                                start = right
                        if start >= end:
                            continue
                        for entity_id in self.ner.get(match.label_, []):
                            self.add_candidate(candidates, text, start, end, entity_id, "ner", 0.80)
        hits = []
        for candidate in self.resolve_overlaps(candidates):
            start, end = candidate.pop("span")
            targets = match_rectangles(start, end, boxes, lines)
            if not targets:
                continue
            if textpage is not None:
                bounds = page.rect * page.derotation_matrix
                padding = fitz.Rect(-0.8, -0.8, 0.8, 0.8)
                targets = [tuple((fitz.Rect(box) + padding) & bounds) for box in targets]
            candidate["page"] = page.number
            candidate["bbox"] = targets[0]
            candidate["locations"] = [(page.number, rect) for rect in targets]
            candidate["target"] = "region"
            if textpage is not None:
                candidate["method"] = "ocr+" + candidate["method"]
            hits.append(candidate)
        if page.number == 0 and textpage is None and "PERSON_NAME" in self.entities:
            headings = self.detect_contact_heading(page, hits)
            if headings:
                regions = [fitz.Rect(box) for _, box in headings[0]["locations"]]
                hits = [
                    hit for hit in hits
                    if hit["type"] != "PERSON_NAME" or not all(
                        any(region.contains(fitz.Rect(box)) for region in regions)
                        for _, box in hit["locations"]
                    )
                ]
                hits = headings + hits
        return self.merge_same_regions(hits)

    def detect_contact_heading(self, page, hits):
        contacts = [fitz.Rect(hit["bbox"]) for hit in hits if hit["type"] in {"EMAIL", "PHONE"}]
        bounds = page.rect * page.derotation_matrix
        contacts = [box for box in contacts if box.y0 < bounds.y0 + bounds.height * 0.25]
        if not contacts:
            return []
        contact = min(contacts, key=lambda box: box.y0)
        flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
        for block in page.get_text("dict", flags=flags)["blocks"]:
            for line in block["lines"]:
                spans = [span for span in line["spans"] if span["text"].strip()]
                if not spans:
                    continue
                value = "".join(span["text"] for span in spans).strip()
                box = fitz.Rect(line["bbox"])
                if not 0 <= contact.y0 - box.y1 <= 110 or box.height < contact.height * 1.45:
                    continue
                if not value.isupper() or regex.fullmatch(r"\p{L}+(?:[-’']\p{L}+)*(?:\s+\p{L}+(?:[-’']\p{L}+)*){1,4}", value) is None:
                    continue
                if regex.search(r"\b(?:resume|résumé|curriculum|vitae|summary|profile|portfolio|engineer|developer|professional|specialist)\b", value, regex.I):
                    continue
                try:
                    labels = get_language_model()(value.title()).ents
                except OSError:
                    return []
                if not any(item.label_ == "PERSON" for item in labels):
                    continue
                candidates = []
                self.add_candidate(candidates, value, 0, len(value), "PERSON_NAME", "header_context", 0.86)
                if candidates:
                    hit = candidates[0]
                    hit.pop("span")
                    occurrences = [box]
                    for match in page.search_for(value):
                        if not any(region.intersects(match) for region in occurrences):
                            occurrences.append(match)
                    hit.update(
                        page=page.number, bbox=tuple(box),
                        locations=[(page.number, tuple(region)) for region in occurrences],
                        target="region", suggested=False,
                    )
                    return [hit]
        return []

    @staticmethod
    def merge_same_regions(hits):
        unique = {}
        for hit in hits:
            key = tuple((page, *(round(value, 2) for value in box)) for page, box in hit["locations"])
            prior = unique.get(key)
            if prior is None:
                unique[key] = hit
                continue
            best = max((prior, hit), key=lambda item: (item["risk"], item["confidence"]))
            unique[key] = {**best, "profiles": sorted(set(prior["profiles"]) | set(hit["profiles"]))}
        return list(unique.values())

    def add_candidate(self, candidates, text, start, end, entity_id, method, confidence):
        value = text[start:end]
        start += len(value) - len(value.lstrip())
        value = value.strip()
        end = start + len(value)
        entity = self.entities[entity_id]
        if not value or not validate(entity.get("validation"), value):
            return
        if entity.get("validation"):
            confidence = min(0.99, confidence + 0.07)
        if confidence < entity["min_confidence"]:
            return
        risk = entity["risk_level"]
        start_of_line = text.rfind("\n", 0, start) + 1
        if not entity.get("fixed_risk") and regex.search(r"\b(?:confidential|restricted|classified)\b", text[start_of_line:start], regex.I):
            risk = max(risk, "L3")
        if risk not in self.risk_levels:
            return
        candidates.append({
            "type": entity_id, "label": entity["display_name"], "category": entity["category"],
            "profiles": entity.get("active_profiles", entity["profiles"]), "risk": risk,
            "confidence": confidence, "method": method, "span": (start, end), "entity": value,
            "suggested": entity.get("action") == "suggest" and not entity.get("review_required"),
        })

    @staticmethod
    def resolve_overlaps(candidates):
        # Resolve exact spans first, then suppress narrower matches whose risk is
        # already represented by a containing match. Keep partial overlaps.
        rank = {"regex": 4, "context": 3, "custom_regex": 3, "dictionary": 2, "ner": 1}
        exact = {}
        for hit in candidates:
            best = exact.get(hit["span"])
            priority = (hit["risk"], rank[hit["method"]], hit["confidence"])
            if best is None or priority > (best["risk"], rank[best["method"]], best["confidence"]):
                if best:
                    hit["profiles"] = sorted(set(hit["profiles"]) | set(best["profiles"]))
                exact[hit["span"]] = hit
            else:
                best["profiles"] = sorted(set(best["profiles"]) | set(hit["profiles"]))
        ordered = sorted(exact.values(), key=lambda hit: (hit["span"][0], -hit["span"][1]))
        accepted, active = [], []
        for candidate in ordered:
            start, end = candidate["span"]
            active = [prior for prior in active if prior["span"][1] > start]
            if any(end <= prior["span"][1] and candidate["risk"] <= prior["risk"] for prior in active):
                continue
            active.append(candidate)
            accepted.append(candidate)
        return accepted
