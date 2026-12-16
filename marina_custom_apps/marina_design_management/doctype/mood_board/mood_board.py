import frappe
from frappe.model.document import Document


class MoodBoard(Document):
    def validate(self):
        from marina_custom_apps.design_management.clean_milestones.team import validate_board
        validate_board(self)
        self.mood_board_name = (self.mood_board_name or "").strip()
        if not self.mood_board_name:
            frappe.throw("Mood Board Name is required")

    def on_update(self):
        old = self.get_doc_before_save()
        if not old or not frappe.db.exists("DocType","Design Code"):
            return
        changed = {k:self.get(k) for k in ("year","season","collection","drop","display_date") if self.get(k) != old.get(k)}
        if changed:
            # paginated to avoid reading all designs into RAM.
            for offset in range(0,1000000,200):
                names = frappe.get_all("Design Code",filters={"mood_board":self.name},pluck="name",
                                      limit_start=offset,limit_page_length=200,order_by="name asc")
                for name in names:
                    # Qualify the UPDATE too, so a stale board list cannot overwrite a moved design.
                    design = frappe.qb.DocType("Design Code")
                    update = frappe.qb.update(design).where(
                        (design.name == name) & (design.mood_board == self.name)
                        & (design.planning_pinned_after_board_move.isnull()
                           | (design.planning_pinned_after_board_move == 0))
                    )
                    for key, value in changed.items():
                        update = update.set(design[key], value)
                    update.run()
                if len(names)<200:break

    def on_trash(self):
        if frappe.db.exists("Design Code",{"mood_board":self.name}):
            frappe.throw("Cannot delete a Mood Board with linked Design Codes")
