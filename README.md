<div align="center">

# 🩸 LifeLine Blood Bank

**A blood bank ERP for Odoo 19: safe blood inventory, thalassemia transfusion care and live impact tracking**

🏆 **1st Place, Odoo AI Hackathon 2026**

![Odoo](https://img.shields.io/badge/Odoo-19.0-714B67?logo=odoo&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-database-4169E1?logo=postgresql&logoColor=white)
![Category](https://img.shields.io/badge/Category-Healthcare-C0392B)
![License](https://img.shields.io/badge/License-LGPL--3-blue)

[The problem](#-the-problem) •
[Features](#-features) •
[Screenshots](#-screenshots) •
[How it works](#-how-it-works) •
[Installation](#-installation) •
[Demo walkthrough](#-demo-walkthrough) •
[Technical design](#-technical-design)

</div>

---

## 💡 The problem

Pakistan has one of the highest rates of thalassemia in the world, and children with thalassemia major need a blood transfusion every few weeks for life. Yet many blood banks still track stock on paper or in spreadsheets, which leads to:

- **Shortages found too late.** Staff only find out a blood group has run out when a patient arrives.
- **Wasted blood.** Units expire on the shelf because nobody can see which ones expire first. Platelets last only 5 days.
- **Unsafe units.** Without a clear screening record, a unit can be issued before infection tests are complete.
- **Missed transfusions.** Thalassemia patients' transfusion dates are tracked by memory, and blood isn't reserved in advance.

**LifeLine** turns this into one connected system: every unit is screened before release, every request gets compatible blood that expires soonest, every thalassemia transfusion gets blood reserved automatically, and the blood bank can see how many days of supply it has left.

---

## ✨ Features

| | Feature | What it does |
|---|---|---|
| 🧑‍🤝‍🧑 | **Donor registry** | Records donors and their donation history, and calculates when each donor is next eligible to donate (90-day interval). |
| 🧪 | **Screening and quarantine** | Every new unit starts in quarantine and is tested for HIV, Hepatitis B, Hepatitis C, syphilis and malaria. A unit can only be marked Safe once all 5 tests are non-reactive. |
| 🩸 | **Component tracking** | Tracks red cell concentrate (35-day shelf life), platelets (5 days) and fresh frozen plasma (365 days), with expiry dates calculated automatically. |
| 🔄 | **Compatible allocation (FEFO)** | Finds safe, unexpired units compatible with the patient's blood group, using ABO/Rh rules for red cells and ABO-only rules for plasma, and picks the units that **expire first**. |
| 🏥 | **Hospital requests** | Requests move through New → Allocated → Issued, sorted by urgency (emergency first), with partial allocation when stock is short. |
| 👶 | **Thalassemia care** | Stores each patient's transfusion plan, calculates the next transfusion date, and **reserves blood automatically** a set number of days before it. |
| 📊 | **Days-of-supply dashboard** | Shows each blood group's safe stock, how many days it will last at the current usage rate, units expiring soon, and a Critical / Low / OK status. |
| 📞 | **Donor recall** | One click creates a call task for every eligible donor of a blood group that's running low, without duplicating calls already scheduled. |
| 📈 | **Impact KPIs** | Live measures: infected units intercepted, wastage rate, near-expiry units rescued, request fill rate, average request-to-issue time, and transfusions due with blood reserved. |
| 🧾 | **Hospital invoicing** | Creates an Odoo invoice for issued blood, using a blood processing fee product. |
| ⏰ | **Automated jobs** | Nightly jobs mark expired units and reserve blood for upcoming thalassemia transfusions. |

---

## 📸 Screenshots

### Thalassemia care
Each patient's transfusion schedule, days until the next transfusion, stock risk and care status in one list.

![Thalassemia patients list](screenshots/thalassemia-patients.png)

<details>
<summary><b>Patient record and transfusion plan</b> (click to expand)</summary>
<br>

Patient details, the transfusion plan (component, units, interval and how many days before to reserve blood), and the full transfusion history.

![Thalassemia patient record](screenshots/patient-record.png)

</details>

### Transfusion request with automatic allocation
A request for a thalassemia patient, with a compatible B- red cell unit already reserved. The unit that expires first was chosen.

![Transfusion request](screenshots/transfusion-request.png)

<details>
<summary><b>Donor record and eligibility</b> (click to expand)</summary>
<br>

Donor details, donation history, and eligibility calculated from the last donation date.

![Donor record](screenshots/donor-record.png)

</details>

<details>
<summary><b>Blood group compatibility</b> (click to expand)</summary>
<br>

All 8 blood groups, with the red cell groups each one can safely receive and its minimum safe stock level.

![Blood groups and compatibility](screenshots/blood-groups.png)

</details>

---

## ⚙️ How it works

### The journey of a blood unit

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Quarantine: Donation recorded
    Quarantine --> Safe: All 5 screening tests non-reactive
    Quarantine --> Discarded: Any test reactive
    Safe --> Reserved: Allocated to a request (FEFO)
    Reserved --> Safe: Units released
    Reserved --> Issued: Issued to hospital
    Safe --> Expired: Nightly job, past expiry date
    Reserved --> Expired: Nightly job, past expiry date
    Issued --> [*]
```

### From a hospital request to issued blood

```mermaid
flowchart LR
    A[🏥 Hospital request<br/>blood group, component,<br/>units, urgency] --> B{Compatible safe units<br/>in stock?}
    B -- Yes --> C[Reserve units that<br/>expire first]
    B -- Some --> D[Partial allocation<br/>+ note on request]
    B -- None --> E[Request waits<br/>📞 Recall donors]
    C --> F[✅ Issue units]
    D --> F
    F --> G[🧾 Create invoice]
```

### Automatic thalassemia transfusion planning

```mermaid
sequenceDiagram
    participant Job as ⏰ Nightly job
    participant P as 👶 Patient plan
    participant R as 📄 Blood request
    participant S as 🩸 Blood stock
    Job->>P: Whose transfusion is due within the reservation window?
    P->>R: Create a transfusion request
    R->>S: Find compatible units, earliest expiry first
    alt Enough stock
        S-->>R: Units reserved
        R-->>P: Status: Blood Reserved
    else Not enough stock
        S-->>R: Shortage
        R-->>P: Status: Pending Allocation (staff recall donors)
    end
```

<details>
<summary><b>How days of supply is calculated</b></summary>
<br>

```
daily usage    = units issued in the last 30 days ÷ 30
days of supply = safe units in stock ÷ daily usage
```

A blood group is marked:
- **Critical** when it has no safe units
- **Low** when it's below its minimum safe stock, or has less than 3 days of supply
- **OK** otherwise

</details>

<details>
<summary><b>Blood compatibility rules</b></summary>
<br>

- **Red cells and platelets** follow ABO and Rh rules. For example, O- can be given to everyone, while AB+ can receive from all groups.
- **Plasma** follows ABO rules only, and the direction is reversed. For example, AB plasma can be given to everyone.
- The rule each component follows is set on the component type, so new components can be added without code changes.

</details>

<details>
<summary><b>Safety rules enforced by the system</b></summary>
<br>

- A unit can't be marked Safe or issued until all 5 infection tests are non-reactive.
- A reactive test result means the unit is discarded and counted as an intercepted infected unit.
- Expired units can't be marked Safe, reserved or issued.
- Collection dates can't be in the future.
- A donor can't donate the same component again before their eligibility interval has passed.
- A unit's blood group and component must be compatible with the request it's allocated to.
- Issued requests can't be cancelled, and each request can only be invoiced once.

</details>

---

## 🚀 Installation

**Requirements:** Odoo 19 (Community or Enterprise) with PostgreSQL. The module uses Odoo's `base`, `mail` and `account` (Invoicing) apps, which are installed automatically.

1. **Clone the repository** into a folder on your Odoo server:
   ```bash
   git clone https://github.com/RoshailAhmad/Lifeline_Blood_Bank.git
   ```

2. **Add the folder to your addons path** in your Odoo configuration file (`odoo.conf`):
   ```ini
   addons_path = /path/to/odoo/addons,/path/to/lifeline-blood-bank
   ```

3. **Restart Odoo**, then:
   - turn on **developer mode** (Settings → Activate the developer mode)
   - go to **Apps → Update Apps List**
   - search for **LifeLine Blood Bank** and click **Activate**

<details>
<summary><b>Install from the command line instead</b></summary>
<br>

```bash
./odoo-bin -c odoo.conf -d lifeline_demo -i lifeline_blood_bank
```

To upgrade after changing the code:

```bash
./odoo-bin -c odoo.conf -d lifeline_demo -u lifeline_blood_bank
```

</details>

> [!NOTE]
> The module installs **demo data** so you can try it straight away: 66 donors, 66 blood units, 33 hospital requests, 6 thalassemia patients and 3 hospitals. All names and phone numbers are made up.

---

## 🎬 Demo walkthrough

Try these steps after installing to see the main features:

1. **Dashboard:** open **LifeLine → Dashboard** to see each blood group's stock, days of supply and status.
2. **Recall donors:** on a blood group marked Low or Critical, click **Recall Donors**. Call tasks are created for every eligible donor.
3. **Screen a unit:** open **Blood Units**, pick a unit in Quarantine, set all 5 tests to Non-Reactive and click **Mark Safe**.
4. **Fill a request:** create a request under **Requests**, click **Find Units**, then **Issue Units** and **Create Invoice**.
5. **Thalassemia care:** open **Thalassemia Care**, pick a patient who is due soon and click **Reserve Blood Now**.
6. **Impact:** open **Impact** to see the live KPIs update.

---

## 🧩 Technical design

### Data model

```mermaid
erDiagram
    DONOR ||--o{ BLOOD_UNIT : donates
    BLOOD_GROUP ||--o{ DONOR : has
    BLOOD_GROUP ||--o{ BLOOD_UNIT : has
    COMPONENT_TYPE ||--o{ BLOOD_UNIT : "is a"
    HOSPITAL ||--o{ BLOOD_REQUEST : sends
    HOSPITAL ||--o{ PATIENT : treats
    PATIENT ||--o{ BLOOD_REQUEST : "needs transfusions"
    BLOOD_REQUEST ||--o{ BLOOD_UNIT : "is allocated"
    BLOOD_REQUEST ||--o| INVOICE : "is billed by"
```

<details>
<summary><b>Models</b></summary>
<br>

| Model | Purpose |
|---|---|
| `lifeline.donor` | Donors, donation history and eligibility |
| `lifeline.blood.unit` | Individual blood units: screening, status and expiry |
| `lifeline.blood.group` | The 8 blood groups, compatibility, stock levels and days of supply |
| `lifeline.component.type` | Red cells, platelets and plasma, with shelf life and compatibility rule |
| `lifeline.blood.request` | Hospital and transfusion requests, allocation, issue and invoicing |
| `lifeline.patient` | Thalassemia patients and their transfusion plans |
| `lifeline.impact` | Live impact KPIs |
| `res.partner` (extended) | Hospitals, with their blood requests |

</details>

<details>
<summary><b>Project structure</b></summary>
<br>

```
lifeline-blood-bank/
├── README.md
├── screenshots/
└── lifeline_blood_bank/            # the Odoo module
    ├── __manifest__.py
    ├── models/                     # business logic
    │   ├── lifeline_blood_unit.py
    │   ├── lifeline_blood_request.py
    │   ├── lifeline_blood_group.py
    │   ├── lifeline_component_type.py
    │   ├── lifeline_donor.py
    │   ├── lifeline_patient.py
    │   ├── lifeline_impact.py
    │   └── res_partner.py
    ├── views/                      # forms, lists, dashboard, reports, menus
    ├── data/                       # blood groups, components, sequences, nightly jobs
    ├── demo/                       # sample donors, units, requests and patients
    ├── security/                   # access rights
    └── static/description/         # app icon
```

</details>

<details>
<summary><b>Engineering notes</b></summary>
<br>

- **Fast dashboard:** stock figures are calculated with grouped database queries (`_read_group`), one query per figure for all blood groups, instead of one query per card.
- **Audit trail:** donors, units, requests and patients use Odoo's chatter (`mail.thread`), so every status change and screening result is recorded with who made it and when.
- **Safe automation:** the nightly reservation job uses a database savepoint for each patient, so one patient's shortage doesn't stop blood being reserved for the others.
- **Readable IDs:** sequences generate IDs like `BU/00067` (blood units), `REQ/00034` (requests) and `THAL/0007` (patients).

</details>

---

## 🗺️ Roadmap

- [ ] Barcode labels for blood units
- [ ] SMS reminders for donor recalls and upcoming transfusions
- [ ] Usage forecasting to predict shortages earlier
- [ ] Blood transfers between partner blood banks

---

## 👤 Author

**Roshail Ahmad**

Built for the Odoo AI Hackathon 2026, where it won 1st place.

## 📄 License

This module is licensed under the [GNU LGPL v3](https://www.gnu.org/licenses/lgpl-3.0.html), as declared in its manifest.
