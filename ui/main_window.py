import dearpygui.dearpygui as dpg

class MainWindow:

    def __init__(self):
        dpg.create_context()

    def create(self):

        with dpg.window(label="AI PDF Redaction Tool", width=900, height=600):

            dpg.add_text("Upload and Review Sensitive Data")

            dpg.add_separator()

            dpg.add_button(label="Load PDF", tag="load_pdf")

            dpg.add_spacing(count=2)

            dpg.add_child_window(tag="review_container", height=400)

            dpg.add_button(label="Apply Redaction", tag="apply_redaction")

    def run(self):

        dpg.create_viewport(title="PDF Redactor", width=900, height=600)
        dpg.setup_dearpygui()
        dpg.show_viewport()
        dpg.start_dearpygui()
        dpg.destroy_context()