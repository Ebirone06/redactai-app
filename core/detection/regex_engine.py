import regex
import yaml
from pathlib import Path

class RegexEngine:

    def __init__(self, rule_file="config/regex_rules.yaml"):
        self.rules = self.load_rules(rule_file)

    def load_rules(self, rule_file):
        with open(rule_file, "r") as f:
            return yaml.safe_load(f)

    def detect(self, extracted_blocks):

        detections = []

        for block in extracted_blocks:

            text = block["text"]

            for entity_type, patterns in self.rules.items():

                for pattern in patterns:

                    matches = regex.findall(pattern, text)

                    for match in matches:

                        detections.append({
                            "entity": match,
                            "type": entity_type,
                            "page": block["page"],
                            "bbox": block["bbox"],
                            "source": "regex",
                            "confidence": 0.95
                        })

        return detections