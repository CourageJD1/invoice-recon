"""Fictional suppliers and the fictional customer that receives their invoices.

Every company name, address and tax number here is invented for test data.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

CUSTOMER_NAME = "Hollowell Consulting Ltd"
CUSTOMER_ADDRESS = ("3rd Floor, 21 Ferrier Row", "London EC2A 9ZZ", "United Kingdom")

# Payees that never send us invoices: used for payments that match nothing.
OTHER_PAYEES = (
    "MARLOW EVENT HIRE",
    "QUAYSIDE PARKING LTD",
    "BLUEFERN SUBSCRIPTIONS",
    "HARTWELL TRAINING CO",
)


@dataclass(frozen=True)
class Product:
    description: str
    min_price: Decimal
    max_price: Decimal
    max_qty: int


def _p(description: str, low: str, high: str, max_qty: int) -> Product:
    return Product(description, Decimal(low), Decimal(high), max_qty)


@dataclass(frozen=True)
class Supplier:
    key: str
    legal_name: str
    short_name: str                   # how payment references name the supplier
    payee_variants: tuple[str, ...]   # how the bank export spells the payee
    address: tuple[str, ...]
    currency: str
    tax_label: str
    tax_rate: Decimal                 # percent
    tax_id_label: str
    tax_id: str
    date_style: str                   # see formatting.format_date
    number_style: str                 # "uk" = 1,234.56, "eu" = 1.234,56
    symbol_position: str              # see formatting.format_money
    number_format: str                # str.format pattern using {n} and optionally {year}
    number_range: tuple[int, int]     # where this supplier's numbering starts
    credit_format: str
    layout: str                       # see render.LAYOUTS
    page_size: str                    # "A4" or "LETTER"
    terms_days: int
    payment_methods: tuple[str, ...]
    customer_ref: str                 # our account number with this supplier
    accent: tuple[float, float, float]
    products: tuple[Product, ...]

    def invoice_number(self, n: int, year: int) -> str:
        return self.number_format.format(n=n, year=year)

    def credit_number(self, n: int, year: int) -> str:
        return self.credit_format.format(n=n, year=year)


SUPPLIERS: tuple[Supplier, ...] = (
    Supplier(
        key="brackenfield",
        legal_name="Brackenfield Office Supplies Ltd",
        short_name="BRACKENFIELD",
        payee_variants=("BRACKENFIELD OFFICE SUP", "Brackenfield Ltd", "BRACKENFIELD OFFICE SUPPLIES LIMITED"),
        address=("Unit 14, Harlow Mill Estate", "Leeds LS12 9QX", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT Reg. No.", tax_id="GB 998 4123 65",
        date_style="dmy_slash", number_style="uk", symbol_position="prefix",
        number_format="INV-{n:05d}", number_range=(10000, 40000), credit_format="CN-{n:05d}",
        layout="classic", page_size="A4", terms_days=30,
        payment_methods=("BACS", "Faster Payment"), customer_ref="HOL-0417",
        accent=(0.13, 0.33, 0.55),
        products=(
            _p("A4 copier paper, box of 5 reams", "18", "32", 20),
            _p("Toner cartridge, black", "45", "95", 6),
            _p("Ballpoint pens, box of 50", "6", "14", 10),
            _p("Archive boxes, pack of 10", "12", "25", 8),
            _p("Desk organiser set", "15", "40", 6),
            _p("Whiteboard markers, pack of 12", "7", "16", 10),
        ),
    ),
    Supplier(
        key="tallowmere",
        legal_name="Tallowmere Print & Design Ltd",
        short_name="TALLOWMERE",
        payee_variants=("TALLOWMERE PRINT", "Tallowmere Print and Design", "TALLOWMERE P&D LTD"),
        address=("38 Cobbler's Yard", "Bristol BS2 8RT", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT No.", tax_id="GB 998 7731 02",
        date_style="d_month_y", number_style="uk", symbol_position="prefix",
        number_format="TPD-{year}-{n:04d}", number_range=(200, 900), credit_format="TPD-CR-{n:03d}",
        layout="modern", page_size="A4", terms_days=14,
        payment_methods=("Faster Payment",), customer_ref="C-2291",
        accent=(0.55, 0.16, 0.32),
        products=(
            _p("Brochure print run, 500 copies", "280", "640", 2),
            _p("Business cards, 250 per box", "22", "45", 10),
            _p("Roller banner with stand", "85", "160", 4),
            _p("Graphic design, per hour", "55", "85", 16),
            _p("Poster print, A1", "9", "18", 30),
        ),
    ),
    Supplier(
        key="corriebank",
        legal_name="Corriebank Facilities Management Ltd",
        short_name="CORRIEBANK",
        payee_variants=("CORRIEBANK FM", "Corriebank Facilities", "CORRIEBANK FACILITIES MGMT"),
        address=("Corriebank House, 2 Wellmeadow Road", "Glasgow G41 3PL", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT Registration", tax_id="GB 998 2054 71",
        date_style="d-mon-y", number_style="uk", symbol_position="code",
        number_format="{n}", number_range=(50000, 70000), credit_format="C{n}",
        layout="minimal", page_size="A4", terms_days=30,
        payment_methods=("BACS",), customer_ref="HOLL01",
        accent=(0.2, 0.2, 0.2),
        products=(
            _p("Office cleaning contract, monthly", "950", "1800", 1),
            _p("HVAC service visit", "180", "420", 2),
            _p("Window cleaning, external", "140", "320", 1),
            _p("Waste collection, per lift", "35", "70", 12),
        ),
    ),
    Supplier(
        key="kestrelhaven",
        legal_name="Kestrelhaven Couriers Ltd",
        short_name="KESTRELHAVEN",
        payee_variants=("KESTRELHAVEN COURIERS", "Kestrelhaven", "KESTRELHAVEN CRS LTD"),
        address=("Bay 3, Thameside Freight Park", "Dartford DA1 5QZ", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT No.", tax_id="GB 998 6610 38",
        date_style="dmy_short", number_style="uk", symbol_position="prefix",
        number_format="KC{n:06d}", number_range=(100000, 400000), credit_format="KCC{n:05d}",
        layout="compact", page_size="A4", terms_days=14,
        payment_methods=("Faster Payment", "BACS"), customer_ref="ACC 88123",
        accent=(0.85, 0.45, 0.1),
        products=(
            _p("Same-day courier, London zones 1-2", "28", "55", 10),
            _p("Next-day parcel, up to 10kg", "9", "18", 25),
            _p("Pallet delivery, UK mainland", "75", "140", 3),
            _p("Fuel surcharge", "4", "12", 1),
        ),
    ),
    Supplier(
        key="aldermoor",
        legal_name="Aldermoor IT Hardware Ltd",
        short_name="ALDERMOOR",
        payee_variants=("ALDERMOOR IT", "Aldermoor IT Hardware", "ALDERMOOR IT HARDWARE LIMITED"),
        address=("Aldermoor Works, 7 Canal Street", "Manchester M4 6EQ", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT Reg. No.", tax_id="GB 998 3389 14",
        date_style="d_mon_y", number_style="uk", symbol_position="prefix",
        number_format="AIT/{year}/{n:04d}", number_range=(1000, 4000), credit_format="AIT/CN/{n:03d}",
        layout="classic", page_size="A4", terms_days=30,
        payment_methods=("BACS",), customer_ref="HC-5530",
        accent=(0.1, 0.4, 0.3),
        products=(
            _p('Laptop, 14" business model', "780", "1350", 4),
            _p('Monitor, 27" QHD', "190", "340", 6),
            _p("USB-C docking station", "110", "210", 6),
            _p("Wireless keyboard and mouse set", "35", "70", 8),
            _p("Laptop sleeve", "15", "30", 8),
        ),
    ),
    Supplier(
        key="fennick",
        legal_name="Fennick & Rowe LLP",
        short_name="FENNICK ROWE",
        payee_variants=("FENNICK AND ROWE", "Fennick & Rowe", "FENNICK ROWE LLP"),
        address=("4 Carrow Court", "Norwich NR1 3HB", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT No.", tax_id="GB 998 9902 47",
        date_style="d_month_y", number_style="uk", symbol_position="prefix",
        number_format="FR-{n:05d}", number_range=(20000, 50000), credit_format="FR-C{n:04d}",
        layout="modern", page_size="A4", terms_days=30,
        payment_methods=("BACS",), customer_ref="Matter 2026-118",
        accent=(0.12, 0.16, 0.3),
        products=(
            _p("Legal advice, partner hours", "320", "450", 6),
            _p("Contract review, associate hours", "180", "260", 10),
            _p("Companies House filing fee (disbursement)", "13", "50", 1),
        ),
    ),
    Supplier(
        key="pebblestone",
        legal_name="Pebblestone Catering Ltd",
        short_name="PEBBLESTONE",
        payee_variants=("PEBBLESTONE CATERING", "Pebblestone", "PEBBLESTONE CATERING LTD"),
        address=("9 Saffron Arches", "Cambridge CB1 2LW", "United Kingdom"),
        currency="GBP", tax_label="VAT", tax_rate=Decimal("20"),
        tax_id_label="VAT No.", tax_id="GB 998 1175 90",
        date_style="dmy_slash", number_style="uk", symbol_position="prefix",
        number_format="#{n}", number_range=(3000, 9000), credit_format="#C{n}",
        layout="compact", page_size="A4", terms_days=14,
        payment_methods=("Faster Payment",), customer_ref="HOLLOWELL",
        accent=(0.3, 0.5, 0.2),
        products=(
            _p("Working lunch platter, serves 10", "85", "140", 4),
            _p("Coffee and pastries, per head", "4.5", "8.5", 40),
            _p("Event catering, per head", "22", "45", 60),
        ),
    ),
    Supplier(
        key="brunnfeld",
        legal_name="Brunnfeld Technik GmbH",
        short_name="BRUNNFELD",
        payee_variants=("BRUNNFELD TECHNIK GMBH", "Brunnfeld Technik", "BRUNNFELD TECHNIK"),
        address=("Am Kranhaus 12", "20457 Hamburg", "Germany"),
        currency="EUR", tax_label="MwSt.", tax_rate=Decimal("19"),
        tax_id_label="USt-IdNr.", tax_id="DE 998 301 442",
        date_style="dmy_dot", number_style="eu", symbol_position="suffix",
        number_format="RE-{year}-{n:05d}", number_range=(1000, 9000), credit_format="GS-{year}-{n:04d}",
        layout="european", page_size="A4", terms_days=30,
        payment_methods=("SEPA",), customer_ref="K-10482",
        accent=(0.0, 0.3, 0.5),
        products=(
            _p("Sensor module SM-40", "64", "120", 20),
            _p("Calibration service", "240", "480", 2),
            _p("Maintenance contract, quarterly", "900", "1600", 1),
            _p("Spare parts kit", "75", "190", 5),
        ),
    ),
    Supplier(
        key="lysdargent",
        legal_name="Lys d'Argent Conseil SARL",
        short_name="LYS DARGENT",
        payee_variants=("LYS D ARGENT CONSEIL", "Lys d'Argent Conseil", "LYS DARGENT CONSEIL SARL"),
        address=("18 rue des Tanneurs", "69002 Lyon", "France"),
        currency="EUR", tax_label="TVA", tax_rate=Decimal("20"),
        tax_id_label="N° TVA", tax_id="FR 99 998123456",
        date_style="dmy_slash", number_style="eu", symbol_position="suffix",
        number_format="F{year}{n:04d}", number_range=(100, 900), credit_format="AV{year}{n:03d}",
        layout="european", page_size="A4", terms_days=45,
        payment_methods=("SEPA",), customer_ref="CL-0388",
        accent=(0.35, 0.2, 0.45),
        products=(
            _p("Consulting, day rate", "850", "1250", 8),
            _p("Workshop facilitation, half day", "600", "900", 2),
            _p("Travel expenses (at cost)", "120", "480", 1),
        ),
    ),
    Supplier(
        key="oosterdijk",
        legal_name="Oosterdijk Data B.V.",
        short_name="OOSTERDIJK",
        payee_variants=("OOSTERDIJK DATA BV", "Oosterdijk Data", "OOSTERDIJK DATA B.V."),
        address=("Kade 41", "3011 AB Rotterdam", "Netherlands"),
        currency="EUR", tax_label="BTW", tax_rate=Decimal("21"),
        tax_id_label="BTW-nr.", tax_id="NL 998 1234 56 B01",
        date_style="dmy_dash", number_style="eu", symbol_position="prefix_space",
        number_format="OD-{n:06d}", number_range=(100000, 300000), credit_format="OD-CN-{n:05d}",
        layout="minimal", page_size="A4", terms_days=30,
        payment_methods=("SEPA",), customer_ref="Debiteur 77215",
        accent=(0.2, 0.2, 0.2),
        products=(
            _p("Managed hosting, monthly", "420", "980", 1),
            _p("Backup storage, per TB", "18", "32", 20),
            _p("Support hours", "85", "120", 12),
        ),
    ),
    Supplier(
        key="velluto",
        legal_name="Velluto Arredi S.r.l.",
        short_name="VELLUTO",
        payee_variants=("VELLUTO ARREDI SRL", "Velluto Arredi", "VELLUTO ARREDI S.R.L."),
        address=("Via dei Tessitori 27", "20144 Milano MI", "Italy"),
        currency="EUR", tax_label="IVA", tax_rate=Decimal("22"),
        tax_id_label="P. IVA", tax_id="IT 99812345678",
        date_style="dmy_slash", number_style="eu", symbol_position="suffix",
        number_format="{n}/{year}", number_range=(100, 600), credit_format="NC {n}/{year}",
        layout="european", page_size="A4", terms_days=60,
        payment_methods=("SEPA",), customer_ref="CLI-2207",
        accent=(0.5, 0.25, 0.1),
        products=(
            _p("Ergonomic office chair", "240", "420", 10),
            _p("Electric standing desk", "520", "860", 6),
            _p("Meeting table, 8 seats", "1100", "1900", 1),
            _p("Delivery and assembly", "90", "260", 1),
        ),
    ),
    Supplier(
        key="saltmarsh",
        legal_name="Saltmarsh Analytics Inc.",
        short_name="SALTMARSH",
        payee_variants=("SALTMARSH ANALYTICS INC", "Saltmarsh Analytics", "SALTMARSH ANALYTICS"),
        address=("410 Harbor Point Blvd, Suite 300", "Baltimore, MD 21231", "USA"),
        currency="USD", tax_label="Sales tax", tax_rate=Decimal("0"),
        tax_id_label="EIN", tax_id="99-8123456",
        date_style="mdy_slash", number_style="uk", symbol_position="prefix",
        number_format="SA-{n:05d}", number_range=(10000, 30000), credit_format="SA-CR-{n:04d}",
        layout="modern", page_size="LETTER", terms_days=30,
        payment_methods=("ACH", "Wire"), customer_ref="CUST-00931",
        accent=(0.05, 0.45, 0.55),
        products=(
            _p("Analytics platform subscription, monthly", "1200", "2400", 1),
            _p("Data engineering, per hour", "140", "190", 30),
            _p("Onboarding package", "1500", "3000", 1),
        ),
    ),
    Supplier(
        key="copperline",
        legal_name="Copperline Telecom LLC",
        short_name="COPPERLINE",
        payee_variants=("COPPERLINE TELECOM LLC", "Copperline Telecom", "COPPERLINE TEL"),
        address=("2200 Meridian Ave, Floor 6", "New York, NY 10016", "USA"),
        currency="USD", tax_label="Sales tax", tax_rate=Decimal("8.875"),
        tax_id_label="Tax ID", tax_id="99-8765432",
        date_style="mon_d_y", number_style="uk", symbol_position="prefix",
        number_format="CT{n:07d}", number_range=(1000000, 3000000), credit_format="CTC{n:06d}",
        layout="classic", page_size="LETTER", terms_days=30,
        payment_methods=("ACH", "Wire"), customer_ref="ACCT 4410-2291",
        accent=(0.6, 0.3, 0.1),
        products=(
            _p("VoIP seat, monthly", "18", "32", 40),
            _p("Video conferencing licence, monthly", "12", "25", 40),
            _p("Desk phone rental, monthly", "6", "12", 20),
        ),
    ),
)

SUPPLIERS_BY_KEY = {s.key: s for s in SUPPLIERS}
