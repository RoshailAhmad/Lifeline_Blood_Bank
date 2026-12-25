from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

# Plasma compatibility depends only on ABO (Rh is not considered for plasma).
# AB plasma is the universal plasma donor; O patients can receive any plasma.
PLASMA_ABO_DONORS = {
    "O": ["O", "A", "B", "AB"],
    "A": ["A", "AB"],
    "B": ["B", "AB"],
    "AB": ["AB"],
}

USAGE_WINDOW_DAYS = 30   # usage rate is averaged over the last 30 days
LOW_SUPPLY_DAYS = 3      # fewer days of supply than this is flagged Low

STOCK_STATUS = [
    ("critical", "Critical"),
    ("low", "Low"),
    ("ok", "Healthy"),
]


class LifelineBloodGroup(models.Model):
    _name = "lifeline.blood.group"
    _description = "Blood Group"
    _order = "sequence, id"

    name = fields.Char(string="Blood Group", required=True)
    abo_type = fields.Selection(
        [("A", "A"), ("B", "B"), ("AB", "AB"), ("O", "O")],
        string="ABO Type",
        required=True,
    )
    rh_factor = fields.Selection(
        [("positive", "Positive"), ("negative", "Negative")],
        string="Rh Factor",
        required=True,
    )
    sequence = fields.Integer(default=10)
    color = fields.Integer(string="Color")

    # Self-referencing many2many: explicit table and column names are required
    compatible_donor_group_ids = fields.Many2many(
        comodel_name="lifeline.blood.group",
        relation="lifeline_blood_group_compat_rel",
        column1="recipient_group_id",
        column2="donor_group_id",
        string="Can Receive From (Red Cells)",
        help="Blood groups whose red cell units are compatible with a "
             "patient of this group. The lab still performs crossmatching "
             "before transfusion.",
    )
    min_stock = fields.Integer(
        string="Minimum Safe Stock",
        default=5,
        help="When safe stock falls below this number, the group is "
             "flagged as low and eligible donors can be recalled.",
    )

    # ------------------------------------------------------------------
    # Live stock figures for the dashboard (computed on the fly)
    # ------------------------------------------------------------------
    safe_count = fields.Integer(string="Safe Units", compute="_compute_stock")
    quarantine_count = fields.Integer(string="In Screening", compute="_compute_stock")
    reserved_count = fields.Integer(string="Reserved", compute="_compute_stock")
    expiring_soon_count = fields.Integer(string="Expiring Soon", compute="_compute_stock")
    component_breakdown = fields.Char(string="By Component", compute="_compute_stock")
    stock_status = fields.Selection(STOCK_STATUS, string="Stock Status", compute="_compute_stock")
    eligible_donor_count = fields.Integer(string="Eligible Donors", compute="_compute_eligible_donor_count")
    daily_usage = fields.Float(string="Avg. Units Used / Day", compute="_compute_stock", digits=(16, 2))
    days_of_supply = fields.Float(string="Days of Supply", compute="_compute_stock", digits=(16, 1))
    supply_label = fields.Char(string="Supply Outlook", compute="_compute_stock")

    _unique_name = models.Constraint(
        "UNIQUE(name)",
        "This blood group already exists.",
    )
    _check_min_stock = models.Constraint(
        "CHECK(min_stock >= 0)",
        "Minimum stock cannot be negative.",
    )

    @api.depends("min_stock")
    def _compute_stock(self):
        Unit = self.env["lifeline.blood.unit"]
        today = fields.Date.context_today(self)
        base_domain = [("blood_group_id", "in", self.ids)]

        # One grouped query per figure instead of one query per card
        by_state = Unit._read_group(
            base_domain + [("state", "in", ("quarantine", "safe", "reserved"))],
            ["blood_group_id", "state"],
            ["__count"],
        )
        by_component = Unit._read_group(
            base_domain + [("state", "=", "safe"), ("expiry_date", ">=", today)],
            ["blood_group_id", "component_type_id"],
            ["__count"],
        )
        expiring_ids = Unit._search(base_domain + [("is_expiring_soon", "=", True)])
        expiring = Unit._read_group(
            [("id", "in", expiring_ids)], ["blood_group_id"], ["__count"]
        )

        usage_since = fields.Datetime.now() - timedelta(days=USAGE_WINDOW_DAYS)
        usage = Unit._read_group(
            base_domain + [("state", "=", "issued"), ("issue_date", ">=", usage_since)],
            ["blood_group_id"],
            ["__count"],
        )
        usage_counts = {g.id: c for g, c in usage}

        state_counts = {(g.id, s): c for g, s, c in by_state}
        component_counts = {}
        for group, component, count in by_component:
            component_counts.setdefault(group.id, []).append((component, count))
        expiring_counts = {g.id: c for g, c in expiring}

        for group in self:
            gid = group.id
            parts = sorted(component_counts.get(gid, []), key=lambda p: p[0].sequence)
            group.safe_count = sum(c for __, c in parts)
            group.quarantine_count = state_counts.get((gid, "quarantine"), 0)
            group.reserved_count = state_counts.get((gid, "reserved"), 0)
            group.expiring_soon_count = expiring_counts.get(gid, 0)
            group.component_breakdown = (
                "  ·  ".join(f"{comp.code} {count}" for comp, count in parts)
                or self.env._("No safe stock")
            )
            # Days of supply = safe stock / average daily usage (last 30 days)
            group.daily_usage = usage_counts.get(gid, 0) / USAGE_WINDOW_DAYS
            if group.safe_count == 0:
                group.days_of_supply = 0.0
                group.supply_label = self.env._("Out of stock")
            elif group.daily_usage:
                group.days_of_supply = group.safe_count / group.daily_usage
                group.supply_label = self.env._(
                    "≈ %(days)s days of supply", days=round(group.days_of_supply, 1)
                )
            else:
                group.days_of_supply = 0.0
                group.supply_label = self.env._("No usage in last 30 days")

            if group.safe_count == 0:
                group.stock_status = "critical"
            elif group.safe_count < group.min_stock or (
                group.daily_usage and group.days_of_supply < LOW_SUPPLY_DAYS
            ):
                group.stock_status = "low"
            else:
                group.stock_status = "ok"

    def _get_compatible_donor_groups(self, component):
        """Donor blood groups whose units of `component` a patient of this
        group can receive."""
        self.ensure_one()
        if component and component.compatibility_rule == "plasma":
            return self.search([("abo_type", "in", PLASMA_ABO_DONORS[self.abo_type])])
        return self.compatible_donor_group_ids

    def _compute_eligible_donor_count(self):
        Donor = self.env["lifeline.donor"]
        for group in self:
            group.eligible_donor_count = Donor.search_count(group._eligible_donor_domain())

    def _eligible_donor_domain(self):
        self.ensure_one()
        return [("blood_group_id", "=", self.id), ("is_eligible", "=", True)]

    # ------------------------------------------------------------------
    # Dashboard buttons
    # ------------------------------------------------------------------
    def action_view_safe_units(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("%(group)s Safe Units", group=self.name),
            "res_model": "lifeline.blood.unit",
            "view_mode": "list,form",
            "domain": [("blood_group_id", "=", self.id), ("state", "=", "safe")],
        }

    def action_view_eligible_donors(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Eligible %(group)s Donors", group=self.name),
            "res_model": "lifeline.donor",
            "view_mode": "list,form",
            "domain": self._eligible_donor_domain(),
        }

    def action_recall_donors(self):
        """Create a 'Call' activity for every eligible donor of this group
        who has not already been scheduled for a recall call."""
        self.ensure_one()
        donors = self.env["lifeline.donor"].search(self._eligible_donor_domain())
        if not donors:
            raise UserError(self.env._(
                "There are no eligible %(group)s donors to recall right now.",
                group=self.name,
            ))
        call_type = self.env.ref("mail.mail_activity_data_call")
        summary = self.env._("Blood recall: %(group)s stock is low", group=self.name)
        already_called = donors.activity_ids.filtered(
            lambda a: a.activity_type_id == call_type and a.summary == summary
        ).mapped("res_id")
        to_call = donors.filtered(lambda d: d.id not in already_called)
        for donor in to_call:
            donor.activity_schedule(
                activity_type_id=call_type.id,
                summary=summary,
                note=self.env._(
                    "%(group)s stock is below the safe level. Please ask the donor "
                    "to come in for donation.",
                    group=self.name,
                ),
                user_id=self.env.user.id,
            )
        # Actions nested inside a notification are not completed by the
        # server, so the browser needs the view list spelled out.
        next_action = self.action_view_eligible_donors()
        next_action["views"] = [[False, "list"], [False, "form"]]
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Donor recall started"),
                "message": self.env._(
                    "%(new)s call task(s) created for eligible %(group)s donors "
                    "(%(skipped)s already scheduled).",
                    new=len(to_call),
                    group=self.name,
                    skipped=len(donors) - len(to_call),
                ),
                "type": "success",
                "sticky": False,
                "next": next_action,
            },
        }
