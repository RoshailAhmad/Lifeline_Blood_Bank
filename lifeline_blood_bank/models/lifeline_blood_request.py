from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError


class LifelineBloodRequest(models.Model):
    _name = "lifeline.blood.request"
    _description = "Hospital Blood Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "priority desc, required_date, id desc"

    name = fields.Char(
        string="Request ID",
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: self.env._("New"),
    )
    hospital_id = fields.Many2one(
        "res.partner",
        string="Hospital",
        required=True,
        tracking=True,
        domain=[("is_hospital", "=", True)],
        ondelete="restrict",
    )
    patient_reference = fields.Char(
        string="Patient Reference",
        help="Hospital MR number or ward/bed reference.",
    )
    blood_group_id = fields.Many2one(
        "lifeline.blood.group",
        string="Patient Blood Group",
        required=True,
        tracking=True,
        ondelete="restrict",
    )
    component_type_id = fields.Many2one(
        "lifeline.component.type",
        string="Component",
        required=True,
        tracking=True,
        ondelete="restrict",
    )
    quantity = fields.Integer(string="Units Requested", required=True, default=1, tracking=True)
    urgency = fields.Selection(
        [("routine", "Routine"), ("urgent", "Urgent"), ("emergency", "Emergency")],
        string="Urgency",
        required=True,
        default="routine",
        tracking=True,
    )
    # Used only for sorting: emergencies first
    priority = fields.Integer(compute="_compute_priority", store=True)
    request_date = fields.Datetime(string="Requested On", default=fields.Datetime.now, readonly=True)
    required_date = fields.Date(string="Required By", default=fields.Date.context_today)
    issue_date = fields.Datetime(string="Issued On", readonly=True, copy=False)

    state = fields.Selection(
        [
            ("draft", "New"),
            ("allocated", "Allocated"),
            ("issued", "Issued"),
            ("cancelled", "Cancelled"),
        ],
        string="Status",
        required=True,
        default="draft",
        copy=False,
        tracking=True,
    )

    unit_ids = fields.One2many("lifeline.blood.unit", "request_id", string="Allocated Units", copy=False)
    allocated_count = fields.Integer(string="Units Allocated", compute="_compute_allocated_count")
    is_short = fields.Boolean(string="Shortage", compute="_compute_allocated_count")
    available_unit_count = fields.Integer(
        string="Compatible Units in Stock",
        compute="_compute_available_unit_count",
        help="Safe, unexpired, compatible units currently available.",
    )
    notes = fields.Text(string="Notes")
    patient_id = fields.Many2one(
        "lifeline.patient",
        string="Thalassemia Patient",
        tracking=True,
        ondelete="set null",
        index=True,
    )

    # Visible only to users with Invoicing rights (others would get access errors)
    invoice_id = fields.Many2one(
        "account.move", string="Invoice", readonly=True, copy=False, tracking=True,
        groups="account.group_account_invoice",
    )
    invoice_state = fields.Selection(
        related="invoice_id.state", string="Invoice Status",
        groups="account.group_account_invoice",
    )

    _check_quantity = models.Constraint(
        "CHECK(quantity > 0)",
        "Units requested must be at least 1.",
    )

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == self.env._("New"):
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("lifeline.blood.request")
                    or self.env._("New")
                )
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft_or_cancelled(self):
        for request in self:
            if request.state not in ("draft", "cancelled"):
                raise UserError(self.env._(
                    "Request %(req)s cannot be deleted. Cancel it first.",
                    req=request.name,
                ))

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("urgency")
    def _compute_priority(self):
        order = {"routine": 0, "urgent": 1, "emergency": 2}
        for request in self:
            request.priority = order.get(request.urgency, 0)

    @api.depends("unit_ids", "quantity", "state")
    def _compute_allocated_count(self):
        for request in self:
            request.allocated_count = len(request.unit_ids)
            request.is_short = (
                request.state == "allocated" and request.allocated_count < request.quantity
            )

    @api.depends("blood_group_id", "component_type_id", "required_date")
    def _compute_available_unit_count(self):
        for request in self:
            if request.blood_group_id and request.component_type_id:
                request.available_unit_count = self.env["lifeline.blood.unit"].search_count(
                    request._get_available_units_domain()
                )
            else:
                request.available_unit_count = 0

    # ------------------------------------------------------------------
    # Allocation logic
    # ------------------------------------------------------------------
    def _get_available_units_domain(self):
        """Safe, unexpired, unallocated units of a compatible blood group
        and the requested component."""
        self.ensure_one()
        # A unit must still be in date on the day the blood is needed
        return self.env["lifeline.blood.unit"]._available_domain(
            self.blood_group_id, self.component_type_id, self.required_date
        )

    def _select_units(self):
        """Pick units for this request.

        Rule 1: ABO/Rh-identical units are preferred, so universal-donor
                stock such as O- is conserved for emergencies.
        Rule 2: within each group, the unit that expires first is issued
                first (FEFO), so blood is used before it expires.
        """
        self.ensure_one()
        candidates = self.env["lifeline.blood.unit"].search(
            self._get_available_units_domain(),
            order="expiry_date asc, id asc",
        )
        identical = candidates.filtered(lambda u: u.blood_group_id == self.blood_group_id)
        compatible = candidates - identical
        return (identical + compatible)[: self.quantity]

    # ------------------------------------------------------------------
    # Button actions
    # ------------------------------------------------------------------
    def action_find_units(self):
        for request in self:
            if request.state != "draft":
                raise UserError(self.env._("Units can only be allocated to a New request."))
            units = request._select_units()
            if not units:
                raise UserError(self.env._(
                    "No safe, unexpired %(component)s units compatible with "
                    "%(group)s are available right now. Consider recalling "
                    "eligible donors.",
                    component=request.component_type_id.name,
                    group=request.blood_group_id.name,
                ))
            units.write({"state": "reserved", "request_id": request.id})
            request.state = "allocated"
            if len(units) < request.quantity:
                request.message_post(body=self.env._(
                    "Partial allocation: only %(found)s of %(wanted)s units were available.",
                    found=len(units),
                    wanted=request.quantity,
                ))
            else:
                request.message_post(body=self.env._(
                    "Allocated %(count)s unit(s): %(units)s",
                    count=len(units),
                    units=", ".join(units.mapped("name")),
                ))
        return True

    def action_release_units(self):
        """Return reserved units to Safe stock and reopen the request."""
        for request in self:
            if request.state != "allocated":
                raise UserError(self.env._("Only allocated requests can release units."))
            reserved = request.unit_ids.filtered(lambda u: u.state == "reserved")
            reserved.write({"state": "safe", "request_id": False})
            # Units that expired or were discarded meanwhile are detached too
            (request.unit_ids - reserved).write({"request_id": False})
            request.state = "draft"
        return True

    def action_issue(self):
        for request in self:
            if request.state != "allocated":
                raise UserError(self.env._("Only allocated requests can be issued."))
            if not request.unit_ids:
                raise UserError(self.env._(
                    "Request %(req)s has no allocated units.", req=request.name
                ))
            # Re-checks screening status and expiry of every unit
            request.unit_ids.with_context(lifeline_issue_from_request=True).action_issue()
            request.write({"state": "issued", "issue_date": fields.Datetime.now()})
            if request.patient_id:
                # Moves the child's schedule forward to the next transfusion
                request.patient_id.last_transfusion_date = fields.Date.context_today(self)
            request.message_post(body=self.env._(
                "Issued %(count)s unit(s) to %(hospital)s.",
                count=len(request.unit_ids),
                hospital=request.hospital_id.name,
            ))
        return True

    def action_cancel(self):
        for request in self:
            if request.state == "issued":
                raise UserError(self.env._("Issued requests cannot be cancelled."))
            if request.state == "allocated":
                request.action_release_units()
            request.state = "cancelled"
        return True

    def action_reset_to_draft(self):
        for request in self:
            if request.state != "cancelled":
                raise UserError(self.env._("Only cancelled requests can be reset."))
            request.state = "draft"
        return True

    # ------------------------------------------------------------------
    # Invoicing
    # ------------------------------------------------------------------
    def action_create_invoice(self):
        """Invoice the hospital a processing fee for each issued unit."""
        self.ensure_one()
        if not self.env.user.has_group("account.group_account_invoice"):
            raise UserError(self.env._(
                "You need Invoicing access rights to create invoices. Ask an administrator to "
                "enable it: Settings > Users > (your user) > Access Rights > Accounting: Invoicing."
            ))
        if self.state != "issued":
            raise UserError(self.env._("Only issued requests can be invoiced."))
        if self.invoice_id:
            raise UserError(self.env._("This request has already been invoiced."))
        product = self.env.ref("lifeline_blood_bank.product_blood_processing_fee", raise_if_not_found=False)
        if not product:
            raise UserError(self.env._("The 'Blood Processing Fee' product is missing."))
        if not self.env["account.journal"].sudo().search([("type", "=", "sale")], limit=1):
            raise UserError(self.env._(
                "No sales journal found. Please set up Invoicing (Accounting settings) first."
            ))

        lines = []
        for component in self.unit_ids.component_type_id:
            units = self.unit_ids.filtered(lambda u: u.component_type_id == component)
            lines.append(Command.create({
                "product_id": product.id,
                "name": self.env._(
                    "%(component)s processing fee (%(units)s)",
                    component=component.name,
                    units=", ".join(units.mapped("name")),
                ),
                "quantity": len(units),
                "price_unit": component.processing_fee,
                "tax_ids": [Command.clear()],
            }))
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.hospital_id.id,
            "invoice_origin": self.name,
            "ref": self.patient_reference or self.name,
            "invoice_line_ids": lines,
        })
        self.invoice_id = invoice
        self.message_post(body=self.env._("Invoice created for %(hospital)s.", hospital=self.hospital_id.name))
        return self.action_view_invoice()

    def action_view_invoice(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Invoice"),
            "res_model": "account.move",
            "view_mode": "form",
            "res_id": self.invoice_id.id,
        }
