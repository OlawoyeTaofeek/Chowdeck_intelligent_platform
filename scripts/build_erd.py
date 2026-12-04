"""Render the operational source ERD with Graphviz.

    make erd            (or: python scripts/build_erd.py)

Writes docs/erd/source_erd.{dot,svg,png}. Requires the Graphviz `dot` binary.
The table spec below mirrors sql/postgres/001-012; update it with the schema.
"""

from __future__ import annotations

import html
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

OUT_DIR = Path("docs/erd")
NAME = "source_erd"

# domain: (cluster label, border/ink colour, header fill, cluster fill)
DOMAINS = {
    "geo": ("GEOGRAPHY", "#1864ab", "#a5d8ff", "#f1f8ff"),
    "cfg": ("COMMERCIAL CONFIGURATION  ·  effective-dated", "#5f3dc4", "#d0bfff", "#f8f5ff"),
    "cust": ("CUSTOMERS", "#2b8a3e", "#b2f2bb", "#f2fcf4"),
    "sup": ("SUPPLY  ·  restaurants & riders", "#d9480f", "#ffd8a8", "#fff8f0"),
    "txn": ("TRANSACTIONS", "#c92a2a", "#ffc9c9", "#fff5f5"),
    "fb": ("FEEDBACK", "#e67700", "#ffec99", "#fffbea"),
}
INK, MUTED, FAINT = "#212529", "#5c6670", "#868e96"
SANS, MONO = "Segoe UI", "Consolas"

TABLES: dict[str, dict] = {}


def table(name: str, domain: str, desc: str, cols: list[tuple[str, str, str, str]]) -> None:
    """cols: (key, column, type, note); key in PK / FK / UQ / ''."""
    TABLES[name] = {"domain": domain, "desc": desc, "cols": cols}


# ----------------------------------------------------------------- geography
table(
    "countries",
    "geo",
    "Markets the platform operates in, with the currency each trades in.",
    [
        ("PK", "country_code", "char(2)", "NG GH KE ZA RW UG"),
        ("UQ", "country_name", "varchar", ""),
        ("", "default_currency", "char(3)", "NGN, KES ..."),
        ("", "is_active", "bool", ""),
    ],
)
table(
    "cities",
    "geo",
    "Cities inside a market. The IANA timezone drives local meal-time demand.",
    [
        ("PK", "city_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("", "city_name", "varchar", "unique per country"),
        ("", "timezone", "varchar", "Africa/Lagos"),
        ("", "latitude, longitude", "numeric", ""),
    ],
)
table(
    "market_launches",
    "geo",
    "When the platform went live in a city. Nothing there may predate it.",
    [
        ("PK", "market_launch_id", "bigint", ""),
        ("FK", "city_id", "bigint", "one per city"),
        ("", "launch_date", "date", ""),
        ("", "launch_status", "varchar", "planned / active / ..."),
    ],
)
table(
    "delivery_zones",
    "geo",
    "Dispatch areas inside a city. Drive delivery pricing and rider allocation.",
    [
        ("PK", "delivery_zone_id", "bigint", ""),
        ("FK", "city_id", "bigint", ""),
        ("", "zone_code, zone_name", "varchar", ""),
        ("", "coverage_radius_km", "numeric", ""),
    ],
)
table(
    "neighborhoods",
    "geo",
    "Named areas where customers live and restaurants trade.",
    [
        ("PK", "neighborhood_id", "bigint", ""),
        ("FK", "city_id", "bigint", ""),
        ("FK", "delivery_zone_id", "bigint", "zone in the same city"),
        ("", "neighborhood_name", "varchar", "unique per city"),
    ],
)

# ----------------------------------------------------------- configuration
table(
    "tax_configs",
    "cfg",
    "VAT per country. A rate change is a new row, never an edit.",
    [
        ("PK", "tax_config_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("", "tax_type", "varchar", "vat / gst / ..."),
        ("", "tax_rate", "numeric", "fraction: 0.075 = 7.5%"),
        ("", "effective_from / to", "timestamptz", ""),
    ],
)
table(
    "service_charge_configs",
    "cfg",
    "Service fee charged to customers: a percentage or a flat amount.",
    [
        ("PK", "service_charge_config_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("", "charge_type", "varchar", "percentage / flat"),
        ("", "percentage_rate, flat_amount", "numeric", "with min / max cap"),
        ("", "effective_from / to", "timestamptz", ""),
    ],
)
table(
    "restaurant_commission_configs",
    "cfg",
    "Commission taken from restaurants, per country and tier.",
    [
        ("PK", "restaurant_commission_config_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("", "restaurant_tier", "varchar", "standard / premium / ..."),
        ("", "commission_rate", "numeric", "fraction: 0.15 = 15%"),
        ("", "effective_from / to", "timestamptz", ""),
    ],
)
table(
    "delivery_fee_configs",
    "cfg",
    "Delivery pricing per zone and distance band.",
    [
        ("PK", "delivery_fee_config_id", "bigint", ""),
        ("FK", "delivery_zone_id", "bigint", ""),
        ("", "min / max_distance_km", "numeric", "distance band"),
        ("", "base_fee, per_km_fee", "money", "with min / max fee"),
        ("", "effective_from / to", "timestamptz", ""),
    ],
)

# ---------------------------------------------------------------- customers
table(
    "customers",
    "cust",
    "People who order food: profile, signup channel and status.",
    [
        ("PK", "customer_id", "bigint", "immutable"),
        ("FK", "country_code", "char(2)", ""),
        ("FK", "city_id", "bigint", "city in that country"),
        ("FK", "neighborhood_id", "bigint", "in that city"),
        ("UQ", "email", "citext", "case-insensitive"),
        ("UQ", "phone_number", "varchar", ""),
        ("", "first_name, last_name", "varchar", ""),
        ("", "gender, date_of_birth", "", ""),
        ("", "signup_channel, signup_at", "", "ios / android / web"),
        ("", "customer_status", "varchar", "active / inactive / ..."),
    ],
)
table(
    "customer_addresses",
    "cust",
    "Saved delivery addresses (home, work, other); at most one default.",
    [
        ("PK", "customer_address_id", "bigint", ""),
        ("FK", "customer_id", "bigint", ""),
        ("FK", "city_id", "bigint", ""),
        ("FK", "neighborhood_id", "bigint", ""),
        ("", "label", "varchar", "home / work / other"),
        ("", "address_line, landmark", "text", ""),
        ("", "is_default, is_active", "bool", ""),
    ],
)

# ------------------------------------------------------------------- supply
table(
    "restaurants",
    "sup",
    "Vendors: location, cuisine, tier, rating and opening hours.",
    [
        ("PK", "restaurant_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("FK", "city_id", "bigint", "city in that country"),
        ("FK", "neighborhood_id", "bigint", ""),
        ("FK", "delivery_zone_id", "bigint", ""),
        ("", "restaurant_name", "varchar", "trigram search"),
        ("", "cuisine_type", "varchar", "nigerian / grills / ..."),
        ("", "restaurant_tier", "varchar", "sets commission"),
        ("", "commission_rate", "numeric", "current, fraction"),
        ("", "rating, rating_count", "", ""),
        ("", "opens_at, closes_at", "time", ""),
    ],
)
table(
    "menu_items",
    "sup",
    "Dishes and drinks a restaurant sells, with current price.",
    [
        ("PK", "menu_item_id", "bigint", ""),
        ("FK", "restaurant_id", "bigint", ""),
        ("", "item_name", "varchar", "trigram search"),
        ("", "category", "varchar", ""),
        ("", "price", "money", ""),
        ("", "is_available", "bool", ""),
    ],
)
table(
    "riders",
    "sup",
    "Delivery riders: vehicle, home zone, status and availability.",
    [
        ("PK", "rider_id", "bigint", ""),
        ("FK", "country_code", "char(2)", ""),
        ("FK", "city_id", "bigint", "city in that country"),
        ("FK", "delivery_zone_id", "bigint", ""),
        ("UQ", "phone_number", "varchar", ""),
        ("", "vehicle_type", "varchar", "motorcycle / bicycle / ..."),
        ("", "rider_status", "varchar", "onboarding / active / ..."),
        ("", "availability_status", "varchar", "offline / available / ..."),
    ],
)

# ------------------------------------------------------------- transactions
table(
    "orders",
    "txn",
    "The central fact: one customer order from one restaurant, with an immutable "
    "pricing snapshot, delivery destination and lifecycle timestamps.",
    [
        ("PK", "order_id", "bigint", ""),
        ("UQ", "order_reference", "varchar", "shown to the customer"),
        ("FK", "customer_id", "bigint", ""),
        ("FK", "restaurant_id", "bigint", ""),
        ("FK", "delivery_address_id", "bigint", "optional, own address"),
        ("FK", "delivery_city_id", "bigint", "+ neighborhood, zone"),
        ("FK", "country_code, currency", "char", "local currency only"),
        ("FK", "tax_config_id", "bigint", "+ tax_rate snapshot"),
        ("FK", "service_charge_config_id", "bigint", "+ rate snapshot"),
        ("FK", "delivery_fee_config_id", "bigint", ""),
        ("FK", "restaurant_commission_config_id", "bigint", "+ commission_rate"),
        ("", "order_status", "varchar", "pending ... delivered"),
        ("", "subtotal + delivery_fee + service_charge", "money", ""),
        ("", "+ vat_amount - discount = total_amount", "money", "CHECK enforced"),
        ("", "ordered_at, accepted_at, ready_at", "timestamptz", "timeline CHECK"),
        ("", "completed_at, cancelled_at", "timestamptz", ""),
    ],
)
table(
    "order_items",
    "txn",
    "Order lines. Name and price are snapshots that survive menu changes.",
    [
        ("PK", "order_item_id", "bigint", ""),
        ("FK", "order_id", "bigint", ""),
        ("FK", "menu_item_id", "bigint", ""),
        ("", "item_name, unit_price", "", "snapshots"),
        ("", "quantity", "int", "qty x price = subtotal"),
        ("", "discount_amount, total_amount", "money", ""),
    ],
)
table(
    "payments",
    "txn",
    "Payment attempts: retries are rows; one attempt at most takes money.",
    [
        ("PK", "payment_id", "bigint", ""),
        ("FK", "order_id, currency", "bigint", "same currency as order"),
        ("", "payment_attempt_number", "smallint", "unique per order"),
        ("", "payment_method", "varchar", "card / mobile_money / ..."),
        ("", "payment_status", "varchar", "pending / successful / ..."),
        ("", "amount, refunded_amount", "money", ""),
        ("UQ", "transaction_ref", "varchar", "provider reference"),
    ],
)
table(
    "deliveries",
    "txn",
    "How an order reached the customer, and when.",
    [
        ("PK", "delivery_id", "bigint", ""),
        ("FK", "order_id", "bigint", "one per order"),
        ("FK", "rider_id", "bigint", "null until assigned"),
        ("", "delivery_status", "varchar", "assigned ... delivered"),
        ("", "distance_km", "numeric", ""),
        ("", "assigned_at, pickup_at", "timestamptz", "timeline CHECK"),
        ("", "delivered_at, estimated_delivery_at", "timestamptz", "late = actual > estimate"),
    ],
)

# ----------------------------------------------------------------- feedback
table(
    "reviews",
    "fb",
    "Ratings after an order: one for the restaurant, one for the rider.",
    [
        ("PK", "review_id", "bigint", ""),
        ("FK", "order_id", "bigint", ""),
        ("FK", "customer_id", "bigint", "= the order's customer"),
        ("FK", "restaurant_id", "bigint", "= the order's restaurant"),
        ("FK", "rider_id", "bigint", "= the delivery's rider"),
        ("", "review_type", "varchar", "restaurant / rider"),
        ("", "rating", "smallint", "1 to 5"),
    ],
)

# --------------------------------------------------------------- relations
# (parent, parent column, child, child column, style)
# style: "1n" one-to-many, "01n" optional one-to-many, "11" one-to-one,
#        "cfg" pricing-rule snapshot, "geo" located-in
RELATIONS = [
    ("countries", "country_code", "cities", "country_code", "1n"),
    ("cities", "city_id", "market_launches", "city_id", "11"),
    ("cities", "city_id", "delivery_zones", "city_id", "1n"),
    ("cities", "city_id", "neighborhoods", "city_id", "1n"),
    ("delivery_zones", "delivery_zone_id", "neighborhoods", "delivery_zone_id", "01n"),
    ("countries", "country_code", "tax_configs", "country_code", "1n"),
    ("countries", "country_code", "service_charge_configs", "country_code", "1n"),
    ("countries", "country_code", "restaurant_commission_configs", "country_code", "1n"),
    ("delivery_zones", "delivery_zone_id", "delivery_fee_configs", "delivery_zone_id", "1n"),
    ("neighborhoods", "neighborhood_id", "customers", "neighborhood_id", "geo"),
    ("neighborhoods", "neighborhood_id", "customer_addresses", "neighborhood_id", "geo"),
    ("delivery_zones", "delivery_zone_id", "restaurants", "delivery_zone_id", "geo"),
    ("delivery_zones", "delivery_zone_id", "riders", "delivery_zone_id", "geo"),
    ("customers", "customer_id", "customer_addresses", "customer_id", "1n"),
    ("customers", "customer_id", "orders", "customer_id", "1n"),
    ("customer_addresses", "customer_address_id", "orders", "delivery_address_id", "01n"),
    ("restaurants", "restaurant_id", "menu_items", "restaurant_id", "1n"),
    ("restaurants", "restaurant_id", "orders", "restaurant_id", "1n"),
    ("tax_configs", "tax_config_id", "orders", "tax_config_id", "cfg"),
    (
        "service_charge_configs",
        "service_charge_config_id",
        "orders",
        "service_charge_config_id",
        "cfg",
    ),
    ("delivery_fee_configs", "delivery_fee_config_id", "orders", "delivery_fee_config_id", "cfg"),
    (
        "restaurant_commission_configs",
        "restaurant_commission_config_id",
        "orders",
        "restaurant_commission_config_id",
        "cfg",
    ),
    ("orders", "order_id", "order_items", "order_id", "1n"),
    ("menu_items", "menu_item_id", "order_items", "menu_item_id", "1n"),
    ("orders", "order_id", "payments", "order_id, currency", "1n"),
    ("orders", "order_id", "deliveries", "order_id", "11"),
    ("riders", "rider_id", "deliveries", "rider_id", "01n"),
    ("orders", "order_id", "reviews", "order_id", "1n"),
    ("deliveries", "order_id", "reviews", "rider_id", "01n"),
]


# ------------------------------------------------------------------ render
def esc(s: str) -> str:
    return html.escape(s, quote=True)


def port(col: str) -> str:
    return "p_" + "".join(c if c.isalnum() else "_" for c in col)


def font(text: str, face: str, size: float, color: str) -> str:
    """A FONT element, or a blank cell: Graphviz rejects an empty <FONT></FONT>."""
    if not text:
        return " "
    return f'<FONT FACE="{face}" POINT-SIZE="{size}" COLOR="{color}">{esc(text)}</FONT>'


def node(name: str, t: dict) -> str:
    _, ink, head, _ = DOMAINS[t["domain"]]
    desc = "<BR/>".join(esc(l) for l in textwrap.wrap(t["desc"], 46))
    rows = [
        (
            f'<TR><TD COLSPAN="4" BGCOLOR="{head}" ALIGN="LEFT" CELLPADDING="7">'
            f'<FONT FACE="{MONO}" POINT-SIZE="15" COLOR="{INK}"><B>{esc(name)}</B></FONT></TD></TR>'
        ),
        (
            f'<TR><TD COLSPAN="4" ALIGN="LEFT" CELLPADDING="6" BALIGN="LEFT">'
            f'<FONT FACE="{SANS}" POINT-SIZE="10.5" COLOR="{MUTED}"><I>{desc}</I></FONT></TD></TR>'
        ),
    ]
    for key, col, typ, note in t["cols"]:
        badge_color = {"PK": "#c92a2a", "FK": ink, "UQ": "#5c6670"}.get(key, FAINT)
        badge = (
            f'<FONT FACE="{SANS}" POINT-SIZE="9" COLOR="{badge_color}"><B>{key}</B></FONT>'
            if key
            else " "
        )
        col_txt = esc(col)
        if key == "PK":
            col_txt = f"<B><U>{col_txt}</U></B>"
        elif key == "FK":
            col_txt = f"<B>{col_txt}</B>"
        rows.append(
            f"<TR>"
            f'<TD ALIGN="LEFT" WIDTH="26" PORT="{port(col)}_in">{badge}</TD>'
            f'<TD ALIGN="LEFT"><FONT FACE="{MONO}" POINT-SIZE="11" COLOR="{INK}">{col_txt}</FONT></TD>'
            f'<TD ALIGN="LEFT">{font(typ, MONO, 10, FAINT)}</TD>'
            f'<TD ALIGN="LEFT" PORT="{port(col)}_out">{font(note, SANS, 9.5, MUTED)}</TD>'
            f"</TR>"
        )
    label = (
        f'<<TABLE BORDER="2" CELLBORDER="0" CELLSPACING="0" CELLPADDING="3" '
        f'COLOR="{ink}" BGCOLOR="white" STYLE="ROUNDED">{"".join(rows)}</TABLE>>'
    )
    return f'    "{name}" [label={label}];'


# Left-to-right columns, following the data flow: reference data -> actors ->
# the order -> what hangs off the order. Pinning columns keeps edges short.
COLUMNS = [
    ["countries"],
    ["cities"],
    [
        "delivery_zones",
        "market_launches",
        "tax_configs",
        "service_charge_configs",
        "restaurant_commission_configs",
    ],
    ["neighborhoods", "delivery_fee_configs"],
    ["customers", "restaurants", "riders"],
    ["customer_addresses", "menu_items"],
    ["orders"],
    ["order_items", "payments", "deliveries"],
    ["reviews"],
]

EDGE_STYLE = {
    # arrowtail = parent end, arrowhead = child end
    "1n": 'arrowtail="teetee" arrowhead="crow" penwidth=1.6',
    "01n": 'arrowtail="teeodot" arrowhead="crow" penwidth=1.6',
    "11": 'arrowtail="teetee" arrowhead="teetee" penwidth=1.6',
    "cfg": 'arrowtail="teetee" arrowhead="crow" style="dashed" penwidth=1.4',
    "geo": 'arrowtail="tee" arrowhead="crow" style="dotted" penwidth=1.2 color="#74c0fc"',
}


def build_dot() -> str:
    out = [
        "digraph ERD {",
        "    graph [rankdir=LR, splines=spline, nodesep=0.45, ranksep=1.1, pad=0.6,",
        '           bgcolor="white", fontname="Segoe UI", labelloc="t", labeljust="l",',
        '           newrank=true, outputorder="nodesfirst"',
        (
            f'           label=<<FONT POINT-SIZE="30" FACE="{SANS}" COLOR="{INK}"><B>Chowdeck Intelligence Platform</B>'
            f"  ·  Operational Source ERD</FONT><BR/>"
            f'<FONT POINT-SIZE="14" FACE="{SANS}" COLOR="{MUTED}">PostgreSQL 17  ·  schema <I>app</I>  ·  19 tables'
            f"  ·  migrations 001-012  ·  the OLTP source every downstream layer reads from</FONT><BR/> >];"
        ),
        '    node  [shape=plain, fontname="Segoe UI"];',
        '    edge  [dir=both, arrowsize=0.9, fontname="Segoe UI"];',
    ]
    for key, (label, ink, _, fill) in DOMAINS.items():
        out.append(f"    subgraph cluster_{key} {{")
        out.append(
            f'        label=<<FONT POINT-SIZE="15" COLOR="{ink}"><B>{esc(label)}</B></FONT>>;'
        )
        out.append(
            f'        style="rounded,filled"; color="{ink}"; fillcolor="{fill}"; penwidth=1.2; margin=18;'
        )
        for name, t in TABLES.items():
            if t["domain"] == key:
                out.append(node(name, t))
        out.append("    }")
    for column in COLUMNS:
        out.append(f"    {{rank=same; {'; '.join(chr(34) + n + chr(34) for n in column)};}}")
    for parent, pcol, child, ccol, style in RELATIONS:
        color = "" if style == "geo" else f' color="{DOMAINS[TABLES[parent]["domain"]][1]}"'
        out.append(
            f'    "{parent}":{port(pcol)}_out:e -> "{child}":{port(ccol)}_in:w [{EDGE_STYLE[style]}{color}];'
        )
    out.append(legend())
    out.append("}")
    return "\n".join(out)


def legend() -> str:
    rows = [
        ("PK", "primary key", "FK", "foreign key", "UQ", "unique"),
    ]
    items = [
        ("<B>─┼┼──&lt;</B>", "one to many"),
        ("<B>─┼o──&lt;</B>", "optional (nullable FK)"),
        ("<B>─┼┼──┼┼─</B>", "one to one"),
        ("<B>- - - &lt;</B>", "pricing rule snapshotted on the order"),
        ("<B>· · · &lt;</B>", "located in (geography)"),
    ]
    body = "".join(
        f'<TR><TD ALIGN="LEFT"><FONT FACE="{MONO}" POINT-SIZE="11">{sym}</FONT></TD>'
        f'<TD ALIGN="LEFT"><FONT POINT-SIZE="11" COLOR="{MUTED}">{txt}</FONT></TD></TR>'
        for sym, txt in items
    )
    notes = [
        "PK primary key  ·  FK foreign key  ·  UQ unique",
        "Every table also has created_at / updated_at (trigger-maintained, used as",
        "the incremental-load watermark). Money is NUMERIC(12,2) in the order's",
        "local currency; rates are fractions 0-1; timestamps are UTC (timestamptz).",
        "Composite FKs keep city ⊂ country and neighborhood / zone ⊂ city.",
    ]
    note_rows = "".join(
        f'<TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="10.5" COLOR="{MUTED}">{esc(n)}</FONT></TD></TR>'
        for n in notes
    )
    del rows
    return (
        '    legend [label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="2" CELLPADDING="4" '
        f'COLOR="#ced4da" STYLE="ROUNDED"><TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="14"><B>Legend</B></FONT></TD></TR>'
        f"{body}{note_rows}</TABLE>>];\n"
        "    {rank=same; legend; countries;}\n"
        "    legend -> countries [style=invis];"
    )


def main() -> int:
    dot_bin = shutil.which("dot")
    if not dot_bin:
        print(
            "Graphviz `dot` not found. Install it from https://graphviz.org/download/",
            file=sys.stderr,
        )
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dot_file = OUT_DIR / f"{NAME}.dot"
    dot_file.write_text(build_dot(), encoding="utf-8")
    for fmt, extra in (("svg", []), ("png", ["-Gdpi=150"])):
        target = OUT_DIR / f"{NAME}.{fmt}"
        subprocess.run([dot_bin, f"-T{fmt}", *extra, str(dot_file), "-o", str(target)], check=True)
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
