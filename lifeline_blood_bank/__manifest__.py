{
    "name": "LifeLine Blood Bank",
    "version": "19.0.5.0.0",
    "summary": "Safe blood inventory, thalassemia transfusion care and live impact tracking",
    "description": """
LifeLine Blood Bank ERP
=======================
Donor registry with eligibility tracking, screened blood unit inventory,
ABO/Rh compatible first-expiry-first-out allocation for hospital requests,
thalassemia transfusion scheduling with automatic blood reservation,
days-of-supply forecasting, low-stock donor recall, live impact KPIs
and hospital invoicing.
    """,
    "author": "Roshail Ahmad",
    "category": "Healthcare",
    "license": "LGPL-3",
    "depends": ["base", "mail", "account"],
    "data": [
        # 1. Security first
        "security/ir.model.access.csv",
        # 2. Master data
        "data/ir_sequence_data.xml",
        "data/lifeline_component_type_data.xml",
        "data/lifeline_blood_group_data.xml",
        "data/product_data.xml",
        "data/ir_cron_data.xml",
        "data/lifeline_impact_data.xml",
        # 3. Views (actions are defined here)
        "views/lifeline_blood_group_views.xml",
        "views/lifeline_component_type_views.xml",
        "views/lifeline_donor_views.xml",
        "views/lifeline_blood_unit_views.xml",
        "views/lifeline_blood_request_views.xml",
        "views/res_partner_views.xml",
        "views/lifeline_reporting_views.xml",
        "views/lifeline_patient_views.xml",
        "views/lifeline_impact_views.xml",
        # 4. Menus always last (they point to the actions above)
        "views/lifeline_menus.xml",
        # 5. Demo data for the pitch (kept under "data" so it loads even if
        #    the database was created without demo data)
        "demo/lifeline_demo_data.xml",
    ],
    "installable": True,
    "application": True,
}
