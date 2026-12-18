import pymupdf as fitz

class PageRenderer:

    def __init__(self, document):
        self.document = document

    def render_page(self, page_number, zoom=2):
        page = self.document.load_page(page_number)

        matrix = fitz.Matrix(zoom, zoom)

        pix = page.get_pixmap(matrix=matrix)

        return pix