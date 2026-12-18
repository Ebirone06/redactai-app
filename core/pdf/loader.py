import pymupdf as fitz

class PDFLoader:

    def __init__(self, file_path):
        self.file_path = file_path
        self.document = None

    def load(self):
        try:
            self.document = fitz.open(self.file_path)
            return self.document
        except Exception as e:
            raise RuntimeError(f"Failed to load PDF: {e}")

    def page_count(self):
        if self.document:
            return len(self.document)
        return 0