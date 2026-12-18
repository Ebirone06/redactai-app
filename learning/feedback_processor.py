from learning.learning_engine import LearningEngine


class FeedbackProcessor:

    def __init__(self):

        self.learning_engine = LearningEngine()

    def process_feedback(self, decisions):

        self.learning_engine.learn(decisions)

        print("Learning memory updated.")