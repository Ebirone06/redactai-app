class ConfidenceEngine:

    HIGH_CONFIDENCE = 0.85

    def is_high_confidence(self, entity):

        confidence = entity.get("confidence", 0)

        return confidence >= self.HIGH_CONFIDENCE