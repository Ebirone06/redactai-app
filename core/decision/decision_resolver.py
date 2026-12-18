class DecisionResolver:

    def __init__(self, policy_engine, confidence_engine):

        self.policy_engine = policy_engine
        self.confidence_engine = confidence_engine

    def resolve(self, entities):

        decisions = []

        for entity in entities:

            entity_type = entity["type"]

            rule = self.policy_engine.get_rule(entity_type)

            decision = "IGNORE"

            if rule == "AUTO_REDACT":

                decision = "AUTO_REDACT"

            elif rule == "AUTO_IF_HIGH_CONFIDENCE":

                if self.confidence_engine.is_high_confidence(entity):
                    decision = "AUTO_REDACT"
                else:
                    decision = "ASK_USER"

            elif rule == "ASK_USER":

                decision = "ASK_USER"

            entity["decision"] = decision

            decisions.append(entity)

        return decisions