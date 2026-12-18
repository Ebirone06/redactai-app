class PDFExporter:

    def __init__(self, document):

        self.document = document

    def save(self, output_path):

        self.document.save(output_path, garbage=4, deflate=True)

        return output_path