from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class LifelineDonor(models.Model):
    _name = "lifeline.donor"
    _description = "Blood Donor"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="Donor Name", required=True, tracking=True)
    phone = fields.Char(string="Phone", tracking=True)
    email = fields.Char(string="Email")
    city = fields.Char(string="City")
    blood_group_id = fields.Many2one(
        "lifeline.blood.group",
        string="Blood Group",
        required=True,
        tracking=True,
        ondelete="restrict",
    )
    notes = fields.Text(string="Notes")
    active = fields.Boolean(default=True)

    unit_ids = fields.One2many("lifeline.blood.unit", "donor_id", string="Blood Units")
    unit_count = fields.Integer(string="Units", compute="_compute_counts")
    donation_count = fields.Integer(string="Donations", compute="_compute_counts")

    # Stored so they can be searched and filtered (e.g. "eligible donors of B-")
    last_donation_date = fields.Date(
        string="Last Donation",
        compute="_compute_eligibility_dates",
        store=True,
    )
    eligible_from_date = fields.Date(
        string="Eligible From",
        compute="_compute_eligibility_dates",
        store=True,
        help="Earliest date this donor may donate again, based on the "
             "donor interval of each component collected.",
    )

    # Depend on today's date, so they are computed on the fly (not stored)
    is_eligible = fields.Boolean(
        string="Eligible to Donate",
        compute="_compute_is_eligible",
        search="_search_is_eligible",
    )
    eligibility_state = fields.Selection(
        [("eligible", "Eligible"), ("not_eligible", "Not Eligible")],
        string="Eligibility",
        compute="_compute_is_eligible",
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("unit_ids")
    def _compute_counts(self):
        for donor in self:
            dated_units = donor.unit_ids.filtered("collection_date")
            donor.unit_count = len(donor.unit_ids)
            # Several components from one bag share a collection date,
            # so a "donation" is counted once per distinct date.
            donor.donation_count = len(set(dated_units.mapped("collection_date")))

    @api.depends(
        "unit_ids.collection_date",
        "unit_ids.component_type_id",
    )
    def _compute_eligibility_dates(self):
        for donor in self:
            units = donor.unit_ids.filtered(
                lambda u: u.collection_date and u.component_type_id
            )
            if not units:
                donor.last_donation_date = False
                donor.eligible_from_date = False
                continue
            donor.last_donation_date = max(units.mapped("collection_date"))
            donor.eligible_from_date = max(
                u.collection_date + timedelta(days=u.component_type_id.donor_interval_days)
                for u in units
            )

    @api.depends("eligible_from_date")
    def _compute_is_eligible(self):
        today = fields.Date.context_today(self)
        for donor in self:
            eligible = not donor.eligible_from_date or donor.eligible_from_date <= today
            donor.is_eligible = eligible
            donor.eligibility_state = "eligible" if eligible else "not_eligible"

    def _search_is_eligible(self, operator, value):
        # Odoo 19 may pass ('in', [True]) instead of ('=', True)
        if operator in ("in", "not in"):
            want_eligible = (True in value) == (operator == "in")
        elif operator in ("=", "!="):
            want_eligible = bool(value) == (operator == "=")
        else:
            return NotImplemented
        today = fields.Date.context_today(self)
        if want_eligible:
            return ["|", ("eligible_from_date", "=", False), ("eligible_from_date", "<=", today)]
        return [("eligible_from_date", ">", today)]

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_record_donation(self):
        """Open a new blood unit form pre-filled with this donor."""
        self.ensure_one()
        if not self.is_eligible:
            raise UserError(self.env._(
                "%(donor)s is not eligible to donate until %(date)s.",
                donor=self.name,
                date=self.eligible_from_date,
            ))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Record Donation"),
            "res_model": "lifeline.blood.unit",
            "view_mode": "form",
            "target": "current",
            "context": {"default_donor_id": self.id},
        }

    def action_view_units(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Blood Units"),
            "res_model": "lifeline.blood.unit",
            "view_mode": "list,form",
            "domain": [("donor_id", "=", self.id)],
            "context": {"default_donor_id": self.id},
        }
