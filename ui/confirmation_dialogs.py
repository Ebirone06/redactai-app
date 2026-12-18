import dearpygui.dearpygui as dpg


class ConfirmationDialogs:

    def confirm_redaction(self, callback):

        with dpg.window(
            modal=True,
            label="Confirm Redaction",
            width=300,
            height=120
        ):

            dpg.add_text("Apply redaction to this document?")

            dpg.add_button(
                label="Yes",
                callback=callback
            )

            dpg.add_button(
                label="Cancel",
                callback=lambda: dpg.delete_item(dpg.last_container())
            )