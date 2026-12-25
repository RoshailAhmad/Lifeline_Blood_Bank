from odoo import fields, models


class LifelineComponentType(models.Model):
    _name = "lifeline.component.type"
    _description = "Blood Component Type"
    _order = "sequence, name"

    name = fields.Char(string="Component", required=True)
    code = fields.Char(string="Code", required=True)
    sequence = fields.Integer(default=10)
    shelf_life_days = fields.Integer(
        string="Shelf Life (Days)",
        required=True,
        default=35,
        help="Days from collection until the unit expires. "
             "Set according to your blood bank's SOP and bag type.",
    )
    donor_interval_days = fields.Integer(
        string="Donor Interval (Days)",
        required=True,
        default=90,
        help="Minimum days a donor must wait before donating again "
             "after giving this component.",
    )
    storage_note = fields.Char(string="Storage Condition")
    compatibility_rule = fields.Selection(
        [
            ("red_cell", "Red Cell Rules"),
            ("plasma", "Plasma Rules (ABO only)"),
        ],
        string="Compatibility Rule",
        required=True,
        default="red_cell",
        help="Red Cell Rules: ABO and Rh must match the patient; O- is the "
             "universal donor. Plasma Rules: ABO is reversed and Rh is not "
             "considered, so AB plasma is the universal donor. "
             "The lab still crossmatches before transfusion.",
    )
    processing_fee = fields.Float(
        string="Processing Fee (per unit)",
        default=1500.0,
        digits="Product Price",
        help="Fee invoiced to hospitals per unit, covering screening, "
             "processing and storage. Set according to your policy.",
    )
    active = fields.Boolean(default=True)

    # Odoo 19 style SQL constraints
    _unique_code = models.Constraint(
        "UNIQUE(code)",
        "Component code must be unique.",
    )
    _check_shelf_life = models.Constraint(
        "CHECK(shelf_life_days > 0)",
        "Shelf life must be greater than zero days.",
    )
    _check_processing_fee = models.Constraint(
        "CHECK(processing_fee >= 0)",
        "Processing fee cannot be negative.",
    )
    _check_donor_interval = models.Constraint(
        "CHECK(donor_interval_days > 0)",
        "Donor interval must be greater than zero days.",
    )
