class TextExtractor:

    def __init__(self, document):
        self.document = document

    def extract(self):
        extracted_data = []

        for page_number in range(len(self.document)):
            page = self.document.load_page(page_number)

            blocks = page.get_text("blocks")

            for block in blocks:
                x0, y0, x1, y1, text, *_ = block

                text = text.strip()

                if not text:
                    continue

                extracted_data.append({
                    "page": page_number,
                    "text": text,
                    "bbox": (x0, y0, x1, y1)
                })

        return extracted_data