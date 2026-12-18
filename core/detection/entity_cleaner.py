class EntityCleaner:

    GENERIC_WORDS = {
        "name",
        "date",
        "patient",
        "phone",
        "email"
    }

    def clean(self, detections):

        unique = {}

        for item in detections:

            key = item["entity"].lower().strip()

            if key in self.GENERIC_WORDS:
                continue

            if key not in unique:
                unique[key] = {**item, "locations": []}
            unique[key]["locations"].append((item["page"], item["bbox"]))

        return list(unique.values())