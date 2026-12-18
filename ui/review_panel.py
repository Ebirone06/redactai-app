import dearpygui.dearpygui as dpg


class ReviewPanel:

    def __init__(self, container_tag="review_container"):
        self.container_tag = container_tag
        self.entities = []

    def load_entities(self, entities):

        self.entities = entities

        dpg.delete_item(self.container_tag, children_only=True)

        with dpg.table(parent=self.container_tag):

            dpg.add_table_column(label="Redact")
            dpg.add_table_column(label="Entity")
            dpg.add_table_column(label="Type")

            for i, entity in enumerate(entities):

                with dpg.table_row():

                    dpg.add_checkbox(
                        tag=f"checkbox_{i}",
                        default_value=(entity["decision"] == "AUTO_REDACT")
                    )

                    dpg.add_text(entity["entity"])
                    dpg.add_text(entity["type"])

    def get_user_decisions(self):

        updated = []

        for i, entity in enumerate(self.entities):

            checked = dpg.get_value(f"checkbox_{i}")

            if checked:
                entity["decision"] = "AUTO_REDACT"
            else:
                entity["decision"] = "IGNORE"

            updated.append(entity)

        return updated