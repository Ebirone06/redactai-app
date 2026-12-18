class DetectionMerger:

    def merge(self, regex_results, nlp_results):

        merged = []

        merged.extend(regex_results)
        merged.extend(nlp_results)

        return merged