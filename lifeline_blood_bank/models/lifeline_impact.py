from datetime import timedelta

from odoo import fields, models

KPI_WINDOW_DAYS = 30


class LifelineImpact(models.Model):
    """Single record that shows LifeLine's live impact figures.
    All values are computed on the fly from real transactions."""

    _name = "lifeline.impact"
    _description = "LifeLine Impact Dashboard"

    name = fields.Char(default="LifeLine Impact", required=True)

    # Patient safety
    reactive_intercepted = fields.Integer(string="Infected Units Intercepted", compute="_compute_kpis")
    units_screened = fields.Integer(string="Units Screened", compute="_compute_kpis")
    # Wastage & efficiency
    wastage_rate = fields.Float(string="Wastage Rate", compute="_compute_kpis")
    wasted_units = fields.Integer(string="Units Wasted", compute="_compute_kpis")
    collected_units = fields.Integer(string="Units Collected", compute="_compute_kpis")
    near_expiry_rescued = fields.Integer(string="Near-Expiry Units Rescued", compute="_compute_kpis")
    units_issued = fields.Integer(string="Units Issued (30 days)", compute="_compute_kpis")
    fill_rate = fields.Float(string="Request Fill Rate", compute="_compute_kpis")
    avg_turnaround_hours = fields.Float(string="Avg. Request-to-Issue Time", compute="_compute_kpis")
    open_request_count = fields.Integer(string="Open Requests", compute="_compute_kpis")
    emergency_open_count = fields.Integer(string="Open Emergencies", compute="_compute_kpis")
    # Thalassemia care
    patient_count = fields.Integer(string="Registered Patients", compute="_compute_kpis")
    due_this_week_count = fields.Integer(string="Transfusions Due This Week", compute="_compute_kpis")
    due_reserved_rate = fields.Float(string="Due Transfusions with Blood Reserved", compute="_compute_kpis")
    at_risk_patient_count = fields.Integer(string="Patients at Stock Risk", compute="_compute_kpis")
    # Supply outlook
    total_safe_units = fields.Integer(string="Safe Units in Stock", compute="_compute_kpis")
    critical_group_count = fields.Integer(string="Critical Blood Groups", compute="_compute_kpis")
    low_group_count = fields.Integer(string="Low Blood Groups", compute="_compute_kpis")
    shortest_supply = fields.Char(string="Shortest Supply", compute="_compute_kpis")
    eligible_donor_count = fields.Integer(string="Eligible Donors", compute="_compute_kpis")
    recall_pending_count = fields.Integer(string="Recall Calls Pending", compute="_compute_kpis")

    def _compute_kpis(self):
        Unit = self.env["lifeline.blood.unit"]
        Request = self.env["lifeline.blood.request"]
        Patient = self.env["lifeline.patient"]
        Group = self.env["lifeline.blood.group"]
        since = fields.Datetime.now() - timedelta(days=KPI_WINDOW_DAYS)

        # --- Patient safety ---
        reactive = Unit.search_count([("discard_reason", "=", "reactive")])
        screened = Unit.search_count([("screening_date", "!=", False)])

        # --- Wastage (all time) ---
        collected = Unit.search_count([])
        wasted = Unit.search_count([("state", "in", ("expired", "discarded"))])

        # --- Issued in the last 30 days ---
        issued_units = Unit.search([("state", "=", "issued"), ("issue_date", ">=", since)])
        rescued = 0
        for unit in issued_units:
            # "Near expiry" = issued in the last 20% of its shelf life
            shelf = unit.component_type_id.shelf_life_days or 1
            days_left = (unit.expiry_date - unit.issue_date.date()).days
            if days_left <= max(1, round(shelf * 0.2)):
                rescued += 1

        issued_requests = Request.search([("state", "=", "issued"), ("issue_date", ">=", since)])
        requested = sum(issued_requests.mapped("quantity"))
        delivered = sum(len(r.unit_ids) for r in issued_requests)
        turnaround = [
            (r.issue_date - r.request_date).total_seconds() / 3600
            for r in issued_requests if r.issue_date and r.request_date
        ]

        # --- Thalassemia care ---
        patients = Patient.search([])
        due = patients.filtered("is_due_this_week")
        reserved_due = due.filtered(lambda p: p.care_status == "reserved")

        # --- Supply outlook ---
        groups = Group.search([])
        with_usage = groups.filtered(lambda g: g.daily_usage)
        shortest = min(with_usage, key=lambda g: g.days_of_supply) if with_usage else Group
        call_type = self.env.ref("mail.mail_activity_data_call", raise_if_not_found=False)
        recall_domain = [("res_model", "=", "lifeline.donor"), ("summary", "like", "Blood recall")]
        if call_type:
            recall_domain.append(("activity_type_id", "=", call_type.id))

        for record in self:
            record.reactive_intercepted = reactive
            record.units_screened = screened
            record.collected_units = collected
            record.wasted_units = wasted
            record.wastage_rate = wasted / collected if collected else 0.0
            record.near_expiry_rescued = rescued
            record.units_issued = len(issued_units)
            record.fill_rate = delivered / requested if requested else 0.0
            record.avg_turnaround_hours = sum(turnaround) / len(turnaround) if turnaround else 0.0
            record.open_request_count = Request.search_count([("state", "in", ("draft", "allocated"))])
            record.emergency_open_count = Request.search_count(
                [("state", "in", ("draft", "allocated")), ("urgency", "=", "emergency")]
            )
            record.patient_count = len(patients)
            record.due_this_week_count = len(due)
            record.due_reserved_rate = len(reserved_due) / len(due) if due else 0.0
            record.at_risk_patient_count = len(patients.filtered("has_stock_risk"))
            record.total_safe_units = sum(groups.mapped("safe_count"))
            record.critical_group_count = len(groups.filtered(lambda g: g.stock_status == "critical"))
            record.low_group_count = len(groups.filtered(lambda g: g.stock_status == "low"))
            record.shortest_supply = (
                f"{shortest.name}: {shortest.supply_label}" if shortest else self.env._("No recent usage")
            )
            record.eligible_donor_count = self.env["lifeline.donor"].search_count([("is_eligible", "=", True)])
            record.recall_pending_count = self.env["mail.activity"].search_count(recall_domain)

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_refresh(self):
        return True  # the form reloads and recomputes every figure

    def action_run_scheduler(self):
        requests = self.env["lifeline.patient"]._cron_reserve_transfusions()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Transfusion scheduler finished"),
                "message": self.env._(
                    "%(count)s transfusion request(s) created: %(names)s",
                    count=len(requests),
                    names=", ".join(requests.mapped("name")) or "-",
                ),
                "type": "success" if requests else "info",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _open(self, xmlid):
        return self.env["ir.actions.act_window"]._for_xml_id(f"lifeline_blood_bank.{xmlid}")

    def action_open_dashboard(self):
        return self._open("lifeline_dashboard_action")

    def action_open_wastage(self):
        return self._open("lifeline_wastage_analysis_action")

    def action_open_patients(self):
        return self._open("lifeline_patient_action")

    def action_open_requests(self):
        return self._open("lifeline_blood_request_action")
