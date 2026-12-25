from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

SCREENING_RESULTS = [
    ("pending", "Pending"),
    ("non_reactive", "Non-Reactive"),
    ("reactive", "Reactive"),
]

# Infections every unit is screened for before release
SCREENING_FIELDS = [
    "screen_hiv",
    "screen_hbv",
    "screen_hcv",
    "screen_syphilis",
    "screen_malaria",
]

# States in which a unit still counts as physically in the blood bank
IN_STOCK_STATES = ("quarantine", "safe", "reserved")

EXPIRING_SOON_DAYS = 3


class LifelineBloodUnit(models.Model):
    _name = "lifeline.blood.unit"
    _description = "Blood Unit"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "expiry_date, id"

    name = fields.Char(
        string="Unit ID",
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: self.env._("New"),
    )
    donor_id = fields.Many2one(
        "lifeline.donor",
        string="Donor",
        required=True,
        tracking=True,
        ondelete="restrict",
    )
    blood_group_id = fields.Many2one(
        related="donor_id.blood_group_id",
        store=True,
        string="Blood Group",
    )
    component_type_id = fields.Many2one(
        "lifeline.component.type",
        string="Component",
        required=True,
        tracking=True,
        ondelete="restrict",
    )
    collection_date = fields.Date(
        string="Collection Date",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    # Depends only on collection date and component, so changing a
    # component's shelf life later does not rewrite existing bags.
    expiry_date = fields.Date(
        string="Expiry Date",
        compute="_compute_expiry_date",
        store=True,
    )
    days_to_expiry = fields.Integer(string="Days to Expiry", compute="_compute_days_to_expiry")
    is_expiring_soon = fields.Boolean(
        string="Expiring Soon",
        compute="_compute_days_to_expiry",
        search="_search_is_expiring_soon",
    )

    state = fields.Selection(
        [
            ("quarantine", "Quarantine"),
            ("safe", "Safe"),
            ("reserved", "Reserved"),
            ("issued", "Issued"),
            ("expired", "Expired"),
            ("discarded", "Discarded"),
        ],
        string="Status",
        required=True,
        default="quarantine",
        copy=False,
        tracking=True,
    )

    # Screening results
    screen_hiv = fields.Selection(SCREENING_RESULTS, string="HIV", default="pending", required=True, tracking=True)
    screen_hbv = fields.Selection(SCREENING_RESULTS, string="Hepatitis B", default="pending", required=True, tracking=True)
    screen_hcv = fields.Selection(SCREENING_RESULTS, string="Hepatitis C", default="pending", required=True, tracking=True)
    screen_syphilis = fields.Selection(SCREENING_RESULTS, string="Syphilis", default="pending", required=True, tracking=True)
    screen_malaria = fields.Selection(SCREENING_RESULTS, string="Malaria", default="pending", required=True, tracking=True)
    screening_date = fields.Datetime(string="Screened On", readonly=True, copy=False)
    screened_by_id = fields.Many2one("res.users", string="Screened By", readonly=True, copy=False)

    issue_date = fields.Datetime(string="Issued On", readonly=True, copy=False)
    discard_reason = fields.Selection(
        [
            ("reactive", "Reactive Screening Result"),
            ("expired", "Expired"),
            ("damaged", "Damaged / Leaking Bag"),
            ("other", "Other"),
        ],
        string="Discard Reason",
        copy=False,
        tracking=True,
    )
    notes = fields.Text(string="Notes")

    # Hospital request this unit is reserved for / issued to (Phase 3)
    request_id = fields.Many2one(
        "lifeline.blood.request",
        string="Request",
        copy=False,
        tracking=True,
        ondelete="restrict",
        index=True,
    )
    hospital_id = fields.Many2one(
        related="request_id.hospital_id",
        string="Hospital",
        store=True,
    )

    _unique_name = models.Constraint(
        "UNIQUE(name)",
        "Unit ID must be unique.",
    )

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == self.env._("New"):
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("lifeline.blood.unit")
                    or self.env._("New")
                )
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("collection_date", "component_type_id")
    def _compute_expiry_date(self):
        for unit in self:
            if unit.collection_date and unit.component_type_id:
                unit.expiry_date = unit.collection_date + timedelta(
                    days=unit.component_type_id.shelf_life_days
                )
            else:
                unit.expiry_date = False

    @api.depends("expiry_date", "state")
    def _compute_days_to_expiry(self):
        today = fields.Date.context_today(self)
        for unit in self:
            if unit.expiry_date:
                unit.days_to_expiry = (unit.expiry_date - today).days
                unit.is_expiring_soon = (
                    unit.state in IN_STOCK_STATES
                    and 0 <= unit.days_to_expiry <= EXPIRING_SOON_DAYS
                )
            else:
                unit.days_to_expiry = 0
                unit.is_expiring_soon = False

    def _search_is_expiring_soon(self, operator, value):
        if operator in ("in", "not in"):
            want = (True in value) == (operator == "in")
        elif operator in ("=", "!="):
            want = bool(value) == (operator == "=")
        else:
            return NotImplemented
        today = fields.Date.context_today(self)
        limit = today + timedelta(days=EXPIRING_SOON_DAYS)
        domain = [
            ("state", "in", list(IN_STOCK_STATES)),
            ("expiry_date", ">=", today),
            ("expiry_date", "<=", limit),
        ]
        if want:
            return domain
        return ["!", "&", "&"] + domain

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _available_domain(self, patient_group, component, needed_by=None):
        """Safe, unallocated units of `component` that a `patient_group`
        patient can receive and that will still be in date on `needed_by`.
        Shared by hospital requests and thalassemia scheduling so both
        follow exactly the same safety rules."""
        today = fields.Date.context_today(self)
        needed_by = max(needed_by or today, today)
        return [
            ("state", "=", "safe"),
            ("request_id", "=", False),
            ("component_type_id", "=", component.id),
            ("blood_group_id", "in", patient_group._get_compatible_donor_groups(component).ids),
            ("expiry_date", ">=", needed_by),
        ]

    def _is_screening_clear(self):
        self.ensure_one()
        return all(self[f] == "non_reactive" for f in SCREENING_FIELDS)

    def _has_reactive_result(self):
        self.ensure_one()
        return any(self[f] == "reactive" for f in SCREENING_FIELDS)

    def _is_expired(self):
        self.ensure_one()
        return bool(self.expiry_date) and self.expiry_date < fields.Date.context_today(self)

    # ------------------------------------------------------------------
    # Constraints (the safety rules, enforced on every save)
    # ------------------------------------------------------------------
    @api.constrains("state", *SCREENING_FIELDS)
    def _check_screening_gate(self):
        """A unit can never be Safe, Reserved or Issued unless every
        screening test is Non-Reactive, no matter how the change is made."""
        for unit in self:
            if unit.state in ("safe", "reserved", "issued") and not unit._is_screening_clear():
                raise ValidationError(self.env._(
                    "SAFETY BLOCK: Unit %(unit)s has not cleared infection "
                    "screening and cannot be released.",
                    unit=unit.name,
                ))

    @api.constrains("collection_date")
    def _check_collection_date(self):
        today = fields.Date.context_today(self)
        for unit in self:
            if unit.collection_date and unit.collection_date > today:
                raise ValidationError(self.env._("Collection date cannot be in the future."))

    @api.constrains("donor_id", "collection_date", "component_type_id")
    def _check_donor_interval(self):
        """Block a new donation before the donor's interval has passed.
        Units with the same collection date are components of the same
        bag, so they are allowed."""
        for unit in self:
            previous_units = self.search([
                ("donor_id", "=", unit.donor_id.id),
                ("id", "!=", unit.id),
                ("collection_date", "<", unit.collection_date),
            ])
            for prev in previous_units:
                eligible_from = prev.collection_date + timedelta(
                    days=prev.component_type_id.donor_interval_days
                )
                if unit.collection_date < eligible_from:
                    raise ValidationError(self.env._(
                        "%(donor)s last donated on %(last)s and is not "
                        "eligible to donate again until %(date)s.",
                        donor=unit.donor_id.name,
                        last=prev.collection_date,
                        date=eligible_from,
                    ))

    @api.constrains("request_id", "blood_group_id", "component_type_id")
    def _check_request_compatibility(self):
        """A unit linked to a request must match the requested component and
        be ABO/Rh compatible with the patient's blood group."""
        for unit in self:
            request = unit.request_id
            if not request:
                continue
            if unit.component_type_id != request.component_type_id:
                raise ValidationError(self.env._(
                    "Unit %(unit)s is %(component)s but request %(req)s needs %(needed)s.",
                    unit=unit.name,
                    component=unit.component_type_id.name,
                    req=request.name,
                    needed=request.component_type_id.name,
                ))
            allowed = request.blood_group_id._get_compatible_donor_groups(request.component_type_id)
            if unit.blood_group_id not in allowed:
                raise ValidationError(self.env._(
                    "INCOMPATIBLE: Unit %(unit)s is %(unit_group)s and cannot be "
                    "given to a %(patient_group)s patient.",
                    unit=unit.name,
                    unit_group=unit.blood_group_id.name,
                    patient_group=request.blood_group_id.name,
                ))

    # ------------------------------------------------------------------
    # Button actions
    # ------------------------------------------------------------------
    def action_mark_safe(self):
        for unit in self:
            if unit.state != "quarantine":
                raise UserError(self.env._("Only units in Quarantine can be marked Safe."))
            if unit._has_reactive_result():
                raise UserError(self.env._(
                    "Unit %(unit)s has a REACTIVE screening result. "
                    "It must be discarded, not released.",
                    unit=unit.name,
                ))
            if not unit._is_screening_clear():
                raise UserError(self.env._(
                    "All screening tests for %(unit)s must be recorded as "
                    "Non-Reactive before it can be marked Safe.",
                    unit=unit.name,
                ))
            if unit._is_expired():
                raise UserError(self.env._("Unit %(unit)s has already expired.", unit=unit.name))
            unit.write({
                "state": "safe",
                "screening_date": fields.Datetime.now(),
                "screened_by_id": self.env.user.id,
            })
        return True

    def action_issue(self):
        for unit in self:
            if unit.state == "quarantine":
                raise UserError(self.env._(
                    "SAFETY BLOCK: Unit %(unit)s is still in Quarantine. "
                    "It has not cleared infection screening and cannot be issued.",
                    unit=unit.name,
                ))
            if unit.state == "reserved" and not self.env.context.get("lifeline_issue_from_request"):
                raise UserError(self.env._(
                    "Unit %(unit)s is reserved for request %(req)s. Issue it from the request.",
                    unit=unit.name,
                    req=unit.request_id.name,
                ))
            if unit.state not in ("safe", "reserved"):
                raise UserError(self.env._(
                    "Unit %(unit)s cannot be issued because its status is %(state)s.",
                    unit=unit.name,
                    state=dict(unit._fields["state"].selection).get(unit.state),
                ))
            if unit._is_expired():
                raise UserError(self.env._(
                    "Unit %(unit)s expired on %(date)s and cannot be issued.",
                    unit=unit.name,
                    date=unit.expiry_date,
                ))
            unit.write({"state": "issued", "issue_date": fields.Datetime.now()})
        return True

    def action_discard(self):
        for unit in self:
            if unit.state in ("issued", "discarded"):
                raise UserError(self.env._("Unit %(unit)s cannot be discarded.", unit=unit.name))
            reason = unit.discard_reason
            if not reason:
                if unit._has_reactive_result():
                    reason = "reactive"
                elif unit._is_expired():
                    reason = "expired"
                else:
                    raise UserError(self.env._(
                        "Please select a Discard Reason for unit %(unit)s first.",
                        unit=unit.name,
                    ))
            vals = {"state": "discarded", "discard_reason": reason}
            if reason == "reactive" and not unit.screening_date:
                # The screening was performed; it is what caught the infection
                vals.update(screening_date=fields.Datetime.now(), screened_by_id=self.env.user.id)
            if unit.state == "reserved":
                vals["request_id"] = False  # free the request slot
            unit.write(vals)
        return True

    # ------------------------------------------------------------------
    # Scheduled action (the cron record is added in Phase 4)
    # ------------------------------------------------------------------
    @api.model
    def _cron_mark_expired_units(self):
        today = fields.Date.context_today(self)
        expired_units = self.search([
            ("state", "in", list(IN_STOCK_STATES)),
            ("expiry_date", "<", today),
        ])
        # Detach reserved units from their request so it shows the shortage
        expired_units.write({"state": "expired", "discard_reason": "expired", "request_id": False})
        return len(expired_units)
