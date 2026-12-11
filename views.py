"""Présentation des lignes tarifaires et copie pour Excel francophone."""

import csv
import io

from domain import PRICE_LABELS, grid_mode, tariff_rows


def price_precision(label):
    unit = label.casefold().replace(" ", "")
    if "€/mwh" in unit:
        return 2
    if "€/kwh" in unit:
        return 4
    if "€/an" in unit:
        return 0
    return None


def formatted_price(value, label, default=2):
    if value is None or value == "":
        return ""
    digits = price_precision(label)
    try:
        return f"{float(value):.{default if digits is None else digits}f}".replace(
            ".", ","
        )
    except (ValueError, TypeError):
        return str(value)


def tariff_column_config(columns):
    import streamlit as st

    return {
        label: st.column_config.NumberColumn(format=f"%.{digits}f")
        for label in columns
        if (digits := price_precision(label)) is not None
    }


def price_records(offer, grid):
    metadata = {
        "Identifiant offre": offer["code"],
        "Offre": offer["name"],
        "Grille": grid["name"],
        "Fluide": offer["fluid"],
        "Clientèle": offer["client"],
        "Fournisseur": offer["supplier"],
        "GRD": offer["grd"],
        "Tarification": grid_mode(offer, grid),
        "Durée (mois)": offer["months"],
        "Statut": grid["status"],
        "Début": grid["start"],
        "Fin": grid["end"] or "",
        "Grille précédente": grid_name(offer, grid["previous"]),
        "ID Haugazel": grid.get("haugazel_id", ""),
    }
    return [
        {
            **metadata,
            "Option": row["option"],
            "Puissance (kVA) / Zone": row["dimension"],
            **{
                label: float(row[key]) if key in row else None
                for key, label in PRICE_LABELS.items()
            },
        }
        for row in tariff_rows(grid)
    ]


def grid_name(offer, grid_id):
    return next((grid["name"] for grid in offer["grids"] if grid["id"] == grid_id), "")


def excel_cell(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return format(value, ".6f").replace(".", ",")
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def excel_tsv(records):
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=list(records[0]), delimiter="\t", lineterminator="\r\n"
    )
    writer.writeheader()
    writer.writerows(
        {key: excel_cell(value) for key, value in row.items()} for row in records
    )
    return output.getvalue()


def export_csv(records):
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=list(records[0]), delimiter=";", lineterminator="\r\n"
    )
    writer.writeheader()
    writer.writerows(
        {key: excel_cell(value) for key, value in row.items()} for row in records
    )
    return output.getvalue().encode("utf-8-sig")


def export_xlsx(records, sheet_name="Grilles"):
    from xlsxwriter import Workbook

    output = io.BytesIO()
    with Workbook(
        output,
        {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False},
    ) as book:
        sheet = book.add_worksheet(sheet_name[:31])
        headers = list(records[0])
        titles = book.add_format(
            {"bold": True, "bg_color": "#162238", "font_color": "#EDF4FF"}
        )
        prices = {
            digits: book.add_format(
                {"num_format": "0" + ("." + "0" * digits if digits else "")}
            )
            for digits in (0, 2, 4, 6)
        }
        sheet.write_row(0, 0, headers, titles)
        for index, record in enumerate(records, start=1):
            for col, key in enumerate(headers):
                value = record[key]
                digits = price_precision(key)
                if digits is None and key == "Valeur":
                    digits = price_precision(record.get("Tarif", ""))
                sheet.write(
                    index,
                    col,
                    value,
                    prices[6 if digits is None else digits]
                    if isinstance(value, float)
                    else None,
                )
        for col, name in enumerate(headers):
            sheet.set_column(col, col, max(12, min(34, len(name) + 3)))
        sheet.freeze_panes(1, 3)
        sheet.autofilter(0, 0, len(records), len(headers) - 1)
    return output.getvalue()


def export_pdf(records, title=None):
    """Tableau tarifaire compact, paginé dans le sens des lignes."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=25,
        rightMargin=25,
        topMargin=24,
        bottomMargin=24,
        title=title or "Grilles tarifaires",
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 8
    body.leading = 10
    from domain import HSC_PERIODS

    key_list = list(PRICE_LABELS)
    short = (
        "Abo HTT",
        "Abo TTC",
        "kWh / HP HTT",
        "kWh / HP TTC",
        "HC HTT",
        "HC TTC",
        *(f"{label} {tax}" for label in HSC_PERIODS.values() for tax in ("HTT", "TTC")),
    )
    columns = [
        ("Offre", "Offre", 1.65),
        ("Grille", "Version", 1.65),
        ("Option", "Option", 0.65),
        ("Puissance (kVA) / Zone", "kVA / zone", 0.8),
        *(
            (PRICE_LABELS[key], label, 0.85)
            for key, label in zip(key_list, short)
            if any(row.get(PRICE_LABELS[key]) is not None for row in records)
        ),
    ]
    if title:
        fields = [
            key
            for key in records[0]
            if any(row.get(key) not in (None, "") for row in records)
        ]
        anchors = [
            key
            for key in (
                "Identifiant offre",
                "Offre",
                "Grille",
                "Date d’effet",
                "Option",
                "Puissance (kVA) / Zone",
                "Palier",
            )
            if key in fields
        ]
        anchors = (anchors or fields[:1])[:3]
        other = [key for key in fields if key not in anchors]
        groups = [
            anchors + other[pos : pos + 8] for pos in range(0, len(other), 8)
        ] or [anchors]
        column_groups = [[(key, key, 1) for key in group] for group in groups]
    else:
        column_groups = [columns]

    def cell(value, label=""):
        if isinstance(value, float):
            value = formatted_price(value, label, default=6)
        return Paragraph(escape("" if value is None else str(value)), body)

    story = [Paragraph(escape(title or "Grilles tarifaires"), styles["Title"])]
    if not title:
        story.append(Paragraph("Abonnement en €/an · consommations en €/kWh", body))
    for group in column_groups:
        total_width = sum(weight for _, _, weight in group)
        cells = [[cell(label) for _, label, _ in group]]
        cells.extend(
            [
                cell(row.get(key), row.get("Tarif", key) if key == "Valeur" else key)
                for key, _, _ in group
            ]
            for row in records
        )
        table = Table(
            cells,
            repeatRows=1,
            colWidths=[
                (doc.width - 12) * weight / total_width for _, _, weight in group
            ],
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#c5eee2")),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#eef4fa")],
                    ),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.extend((table, Spacer(1, 12)))
    doc.build(story)
    return output.getvalue()


def rectangular(rows):
    fields = dict.fromkeys(field for row in rows for field in row)
    return [{field: row.get(field) for field in fields} for row in rows]
