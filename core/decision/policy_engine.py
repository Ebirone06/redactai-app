import yaml


class PolicyEngine:

    def __init__(self, policy_file="config/policy.yaml"):

        with open(policy_file, "r") as f:
            self.policy = yaml.safe_load(f)

    def get_rule(self, entity_type):

        return self.policy.get(entity_type, "IGNORE")