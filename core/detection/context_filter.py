class ContextFilter:

    # Words that appear in document headers/labels
    GENERIC_TERMS = {
        "science",
        "subject applied",
        "applicant details",
        "optional language applied",
        "mark sheet",
        "date",
        "name",
        "details",
        "form",
        "application"
    }

    MIN_LENGTH = 3


    def filter(self, entities):

        filtered = []

        for entity in entities:

            text = entity["entity"].strip().lower()

            # Remove very short tokens
            if len(text) < self.MIN_LENGTH:
                continue

            # Remove generic document labels
            if text in self.GENERIC_TERMS:
                continue

            # Remove entities with too many symbols
            if text.count("?") > 2:
                continue

            # Remove all-uppercase labels
            if text.isupper() and len(text.split()) > 1:
                continue

            filtered.append(entity)

        return filtered