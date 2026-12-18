from learning.memory_db import MemoryDB


class LearningEngine:

    def __init__(self):

        self.db = MemoryDB()

    def apply_memory_bias(self, entities):

        updated = []

        for entity in entities:

            past_decision = self.db.get_decision(entity["entity"])

            if past_decision:

                entity["decision"] = past_decision
                entity["source"] = "memory"

            updated.append(entity)

        return updated

    def learn(self, entities):

        for entity in entities:

            self.db.store(
                entity["entity"],
                entity["type"],
                entity["decision"],
                entity.get("confidence", 0.5)
            )