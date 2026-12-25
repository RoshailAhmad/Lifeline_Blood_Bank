from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_hospital = fields.Boolean(
        string="Is a Hospital",
        help="Tick for hospitals that request blood from the blood bank.",
    )
    blood_request_ids = fields.One2many(
        "lifeline.blood.request",
        "hospital_id",
        string="Blood Requests",
    )
    blood_request_count = fields.Integer(
        string="Blood Request Count",
        compute="_compute_blood_request_count",
    )

    @api.depends("blood_request_ids")
    def _compute_blood_request_count(self):
        for partner in self:
            partner.blood_request_count = len(partner.blood_request_ids)

    def action_view_blood_requests(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Blood Requests"),
            "res_model": "lifeline.blood.request",
            "view_mode": "list,form",
            "domain": [("hospital_id", "=", self.id)],
            "context": {"default_hospital_id": self.id},
        }
