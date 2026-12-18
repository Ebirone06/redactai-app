import spacy

class NLPEngine:

    def __init__(self, model="en_core_web_sm"):
        self.nlp = spacy.load(model)

    def detect(self, extracted_blocks):

        detections = []

        for block in extracted_blocks:

            text = block["text"]

            doc = self.nlp(text)

            for ent in doc.ents:

                detections.append({
                    "entity": ent.text,
                    "type": ent.label_,
                    "page": block["page"],
                    "bbox": block["bbox"],
                    "source": "nlp",
                    "confidence": 0.80
                })

        return detections