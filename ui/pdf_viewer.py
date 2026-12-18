import dearpygui.dearpygui as dpg

class PDFViewer:

    def __init__(self):
        self.texture_tag = "pdf_texture"

    def show_page(self, pixmap):

        width = pixmap.width
        height = pixmap.height

        image_data = pixmap.samples

        if not dpg.does_item_exist(self.texture_tag):

            with dpg.texture_registry():
                dpg.add_static_texture(
                    width,
                    height,
                    image_data,
                    tag=self.texture_tag
                )

            dpg.add_image(self.texture_tag)

        else:

            dpg.set_value(self.texture_tag, image_data)