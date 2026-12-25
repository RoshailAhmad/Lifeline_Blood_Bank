from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

CARE_STATUS = [
    ("reserved", "Blood Reserved"),
    ("awaiting_stock", "Pending Allocation"),
    ("overdue", "Overdue"),
    ("due_soon", "Due Soon"),
    ("on_track", "On Track"),
    ("not_scheduled", "Not Scheduled"),
]

DUE_WINDOW_DAYS = 7  # "due this week"


class LifelinePatient(models.Model):
    _name = "lifeline.patient"
    _description = "Thalassemia Patient"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "next_transfusion_date, name"

    name = fields.Char(string="Patient Name", required=True, tracking=True)
    code = fields.Char(
        string="Patient ID",
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: self.env._("New"),
    )
    date_of_birth = fields.Date(string="Date of Birth")
    age = fields.Integer(string="Age", compute="_compute_age")
    guardian_name = fields.Char(string="Guardian", tracking=True)
    guardian_phone = fields.Char(string="Guardian Phone")
    blood_group_id = fields.Many2one(
        "lifeline.blood.group", string="Blood Group", required=True,
        tracking=True, ondelete="restrict",
    )
    hospital_id = fields.Many2one(
        "res.partner", string="Treatment Centre", required=True, tracking=True,
        domain=[("is_hospital", "=", True)], ondelete="restrict",
    )
    component_type_id = fields.Many2one(
        "lifeline.component.type", string="Component", required=True,
        default=lambda self: self.env.ref(
            "lifeline_blood_bank.component_red_cells", raise_if_not_found=False
        ),
        ondelete="restrict",
    )
    units_per_transfusion = fields.Integer(string="Units per Transfusion", required=True, default=1)
    transfusion_interval_days = fields.Integer(
        string="Transfusion Every (Days)", required=True, default=21,
        help="Set by the treating doctor. Many patients are transfused every few weeks.",
    )
    reserve_days_before = fields.Integer(
        string="Reserve Blood (Days Before)", required=True, default=3,
        help="How many days before the transfusion LifeLine reserves blood automatically.",
    )
    last_transfusion_date = fields.Date(string="Last Transfusion", tracking=True)
    # Computed from the last transfusion, but can be overridden by staff
    next_transfusion_date = fields.Date(
        string="Next Transfusion",
        compute="_compute_next_transfusion_date",
        store=True,
        readonly=False,
        tracking=True,
    )
    notes = fields.Text(string="Clinical Notes")
    active = fields.Boolean(default=True)

    request_ids = fields.One2many("lifeline.blood.request", "patient_id", string="Transfusion Requests")
    transfusion_count = fields.Integer(string="Transfusions", compute="_compute_transfusion_stats")
    open_request_id = fields.Many2one(
        "lifeline.blood.request", string="Open Request", compute="_compute_transfusion_stats"
    )
    care_status = fields.Selection(CARE_STATUS, string="Care Status", compute="_compute_care_status")
    days_until_transfusion = fields.Integer(string="Days Until", compute="_compute_care_status")
    has_stock_risk = fields.Boolean(
        string="Stock Risk", compute="_compute_care_status",
        help="Not enough compatible units in stock for the next transfusion.",
    )
    is_due_this_week = fields.Boolean(
        string="Due This Week", compute="_compute_care_status", search="_search_is_due_this_week",
    )

    _unique_code = models.Constraint("UNIQUE(code)", "Patient ID must be unique.")
    _check_units = models.Constraint("CHECK(units_per_transfusion > 0)", "Units per transfusion must be at least 1.")
    _check_interval = models.Constraint("CHECK(transfusion_interval_days > 0)", "Transfusion interval must be positive.")
    _check_reserve = models.Constraint("CHECK(reserve_days_before >= 0)", "Reserve days cannot be negative.")

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("code") or vals.get("code") == self.env._("New"):
                vals["code"] = (
                    self.env["ir.sequence"].next_by_code("lifeline.patient") or self.env._("New")
                )
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("date_of_birth")
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for patient in self:
            patient.age = relativedelta(today, patient.date_of_birth).years if patient.date_of_birth else 0

    @api.depends("last_transfusion_date", "transfusion_interval_days")
    def _compute_next_transfusion_date(self):
        for patient in self:
            if patient.last_transfusion_date:
                patient.next_transfusion_date = patient.last_transfusion_date + timedelta(
                    days=patient.transfusion_interval_days
                )
            else:
                patient.next_transfusion_date = False

    @api.depends("request_ids.state")
    def _compute_transfusion_stats(self):
        for patient in self:
            patient.transfusion_count = len(patient.request_ids.filtered(lambda r: r.state == "issued"))
            open_requests = patient.request_ids.filtered(lambda r: r.state in ("draft", "allocated"))
            patient.open_request_id = open_requests[:1]

    @api.depends(
        "next_transfusion_date", "reserve_days_before", "request_ids.state",
        "blood_group_id", "component_type_id", "units_per_transfusion",
    )
    def _compute_care_status(self):
        today = fields.Date.context_today(self)
        Unit = self.env["lifeline.blood.unit"]
        for patient in self:
            open_request = patient.open_request_id
            next_date = patient.next_transfusion_date
            patient.days_until_transfusion = (next_date - today).days if next_date else 0
            patient.is_due_this_week = bool(next_date) and next_date <= today + timedelta(days=DUE_WINDOW_DAYS)

            if open_request.state == "allocated":
                status = "reserved"
            elif open_request.state == "draft":
                status = "awaiting_stock"
            elif not next_date:
                status = "not_scheduled"
            elif next_date < today:
                status = "overdue"
            elif next_date <= today + timedelta(days=patient.reserve_days_before):
                status = "due_soon"
            else:
                status = "on_track"
            patient.care_status = status

            if status == "reserved" or not next_date or not patient.blood_group_id or not patient.component_type_id:
                patient.has_stock_risk = False
            else:
                available = Unit.search_count(
                    Unit._available_domain(patient.blood_group_id, patient.component_type_id, next_date)
                )
                patient.has_stock_risk = available < patient.units_per_transfusion

    def _search_is_due_this_week(self, operator, value):
        if operator in ("in", "not in"):
            want = (True in value) == (operator == "in")
        elif operator in ("=", "!="):
            want = bool(value) == (operator == "=")
        else:
            return NotImplemented
        limit = fields.Date.context_today(self) + timedelta(days=DUE_WINDOW_DAYS)
        if want:
            return [("next_transfusion_date", "!=", False), ("next_transfusion_date", "<=", limit)]
        return ["|", ("next_transfusion_date", "=", False), ("next_transfusion_date", ">", limit)]

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------
    def _reserve_blood(self):
        """Create (or reuse) the transfusion request for this patient's next
        transfusion and try to allocate units. Returns the request."""
        self.ensure_one()
        if self.open_request_id:
            return self.open_request_id
        if not self.next_transfusion_date:
            raise UserError(self.env._(
                "Set the last or next transfusion date for %(patient)s first.", patient=self.name
            ))
        today = fields.Date.context_today(self)
        request = self.env["lifeline.blood.request"].create({
            "hospital_id": self.hospital_id.id,
            "patient_id": self.id,
            "patient_reference": f"{self.code} {self.name}",
            "blood_group_id": self.blood_group_id.id,
            "component_type_id": self.component_type_id.id,
            "quantity": self.units_per_transfusion,
            "urgency": "urgent" if self.next_transfusion_date <= today else "routine",
            "required_date": max(self.next_transfusion_date, today),
            "notes": self.env._("Scheduled thalassemia transfusion (auto-created by LifeLine)."),
        })
        try:
            with self.env.cr.savepoint():
                request.action_find_units()
            self.message_post(body=self.env._(
                "Blood reserved for the transfusion on %(date)s: %(units)s (%(req)s).",
                date=self.next_transfusion_date,
                units=", ".join(request.unit_ids.mapped("name")),
                req=request.name,
            ))
        except UserError as error:
            # Keep the request open so staff see the shortage and recall donors
            self.message_post(body=self.env._(
                "Could not reserve blood for %(date)s: %(reason)s Request %(req)s is waiting for stock.",
                date=self.next_transfusion_date,
                reason=error.args[0],
                req=request.name,
            ))
        return request

    def action_reserve_blood(self):
        self.ensure_one()
        request = self._reserve_blood()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Transfusion Request"),
            "res_model": "lifeline.blood.request",
            "view_mode": "form",
            "res_id": request.id,
        }

    def action_view_requests(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Transfusion History"),
            "res_model": "lifeline.blood.request",
            "view_mode": "list,form",
            "domain": [("patient_id", "=", self.id)],
            "context": {"default_patient_id": self.id, "search_default_open": 0},
        }

    @api.model
    def _cron_reserve_transfusions(self):
        """Nightly: reserve blood for every patient whose transfusion falls
        within their reservation window and who has no open request."""
        today = fields.Date.context_today(self)
        candidates = self.search([
            ("next_transfusion_date", "!=", False),
            ("next_transfusion_date", "<=", today + timedelta(days=DUE_WINDOW_DAYS)),
        ])
        created = self.env["lifeline.blood.request"]
        for patient in candidates:
            window_start = patient.next_transfusion_date - timedelta(days=patient.reserve_days_before)
            if today >= window_start and not patient.open_request_id:
                created |= patient._reserve_blood()
        return created
