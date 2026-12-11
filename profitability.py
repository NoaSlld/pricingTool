"""Matrice de rentabilité par grille tarifaire et par profil client."""

import io
from pathlib import Path
from unicodedata import normalize

import altair as alt
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

from domain import (
    FLUIDS,
    PRICE_LABELS,
    active_grids,
    decimal_value,
    family,
    paris_today,
    price_fields,
    tariff_row,
    tariff_rows,
)
from grid_margins import stored_gross_margin
from management_costs import fixed_defaults, line_costs
from market import reference_records
from market_rates import benchmarks
from pricing import GROSS_MARGIN_HELP, annual_bill, gross_pdl
from shared_costs import shared_snapshot

SHADES = {
    "Gaz · Commercialisée": "#4D9CFF",
    "Gaz · Portefeuille": "#97C9FF",
    "Électricité · Commercialisée": "#F96368",
    "Électricité · Portefeuille": "#FFAAAD",
}
PROFILE_MARKS = {"Profil 1": "square", "Profil 2": "triangle-up"}
X_AXIS = "Écart à la référence TTC (%)"
Y_AXIS = "Marge brute annuelle (€)"


def reference_bill(market, profile, kind):
    option, dimension = profile["option"], profile["dimension"]
    for entry in market:
        if entry["kind"] != kind:
            continue
        compatible = [
            row
            for row in benchmarks(entry)
            if row["option"] == option
            and (kind == "PRVG" or row["dimension"] in ("", dimension))
        ]
        for row in sorted(compatible, key=lambda row: row["dimension"] != dimension):
            total = annual_bill(
                profile["volume"],
                profile["hc_share"],
                row["subscription"],
                row["hp"],
                row["hc"],
            )[2]
            if total > 0:
                return total, row["date"]
    return None


def tariff_issues(grid, row, profile):
    option, dimension = profile["option"], profile["dimension"]
    if row is None:
        available = tariff_rows(grid)
        dimensions = sorted(
            {item["dimension"] for item in available if item["option"] == option}
        )
        if dimensions:
            return f"Ligne {option} · {dimension} absente. Paliers saisis : {', '.join(dimensions)}."
        options = ", ".join(sorted({item["option"] for item in available}))
        return f"Option {option} absente. Options saisies : {options or 'aucune'}."
    issues = []
    for field in price_fields(option):
        value = row.get(field)
        if value is None or value == "":
            issues.append(f"{PRICE_LABELS[field]} : manquant")
            continue
        try:
            if decimal_value(value) < 0:
                raise ValueError
        except ValueError:
            issues.append(f"{PRICE_LABELS[field]} : valeur invalide")
    return " · ".join(issues)


def missing_cost_fields(costs, fluid):
    fields = [
        (
            "fixed",
            "fixed_network",
            "TURPE fixe" if fluid == "Électricité" else "ATRD fixe",
        ),
        (
            "variable",
            "network",
            "TURPE variable" if fluid == "Électricité" else "ATRT / ATRD variable",
        ),
    ]
    if fluid == "Électricité":
        fields.append(("variable", "capacity", "Garantie de capacité"))
    return [
        label for group, field, label in fields if costs[group].get(field) in ("", None)
    ]


def profitability_points(records, selected, market, settings, market_schedules, day):
    points, omitted = [], []
    for slot, profile in selected:
        fluid = family(profile["fluid"])
        kind = "PRVG" if fluid == "Gaz" else "TRVe"
        benchmark = reference_bill(market, profile, kind)
        volume, share = profile["volume"], profile["hc_share"]
        defaults, _ = settings[fluid]
        for record in records:
            offer = record["data"]
            if offer["fluid"] != profile["fluid"]:
                continue
            for grid in active_grids(offer, day):
                row = tariff_row(grid, profile["option"], profile["dimension"])
                details = {
                    "Offre": offer["name"],
                    "Grille": grid["name"],
                    "Profil": profile["name"],
                    "Ligne recherchée": f"{profile['option']} · {profile['dimension']}",
                }
                issues = [tariff_issues(grid, row, profile)]
                if benchmark is None:
                    issues.append(
                        f"Référence {kind} absente ou incomplète pour cette ligne."
                    )
                if row is None:
                    omitted.append(
                        {**details, "À vérifier": " ".join(filter(None, issues))}
                    )
                    continue
                try:
                    gross = stored_gross_margin(grid, row, volume, share)
                    costs = (
                        line_costs(grid, row, share, defaults)
                        if gross is None
                        else None
                    )
                    if costs and missing_cost_fields(costs, fluid):
                        available = {
                            **market_schedules[fluid],
                            **grid.get("shared_costs", {}),
                        }
                        costs = line_costs(
                            dict(grid, shared_costs=available), row, share, defaults
                        )
                    if not costs and gross is None:
                        issues.append("Fiche Composantes de cette ligne absente.")
                    elif costs and (missing := missing_cost_fields(costs, fluid)):
                        issues.append(
                            "Composantes ou barèmes à renseigner : "
                            + ", ".join(missing)
                            + "."
                        )
                    if any(issues):
                        omitted.append(
                            {**details, "À vérifier": " ".join(filter(None, issues))}
                        )
                        continue
                    reference, effective_date = benchmark
                    if gross is None:
                        gross = gross_pdl(
                            row, volume, share, costs, grid.get("ttc_policy")
                        )
                    bill = annual_bill(
                        volume,
                        share,
                        row["abo_ttc"],
                        row["energy_ttc"],
                        row.get("hc_ttc"),
                    )[2]
                except ValueError as exc:
                    issues.append(f"Erreur de calcul : {exc}")
                    omitted.append(
                        {**details, "À vérifier": " ".join(filter(None, issues))}
                    )
                    continue
                status = grid["status"]
                points.append(
                    {
                        "Offre": offer["name"],
                        "Grille": grid["name"],
                        "Fluide et statut": f"{fluid} · {status}",
                        "Profil": profile["name"],
                        "Repère": slot,
                        "Référence": kind,
                        "Date de référence": effective_date,
                        "Facture annuelle TTC (€)": float(bill),
                        "Facture de référence TTC (€)": float(reference),
                        X_AXIS: float((bill / reference - 1) * 100),
                        Y_AXIS: float(gross["margin"]),
                        "Taux de marge brute (%)": float(gross["rate"])
                        if gross["rate"] is not None
                        else None,
                    }
                )
    return points, omitted


def profitability_chart(points):
    """Produit une image autonome avec des axes centrés, même sans point."""
    extent_x = max([5, *(abs(row[X_AXIS]) * 1.18 for row in points)])
    extent_y = max([20, *(abs(row[Y_AXIS]) * 1.22 for row in points)])
    left, top, right, bottom = 132, 52, 1060, 478
    width, height = right - left, bottom - top
    radius = 8
    image = Image.new("RGB", (1100, 595), "#101A2B")
    draw = ImageDraw.Draw(image)
    ink, muted = "#EDF4FF", "#B6C5D8"
    font_path = next(
        (
            path
            for path in (
                "/System/Library/Fonts/Supplemental/Arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "C:/Windows/Fonts/arial.ttf",
            )
            if Path(path).is_file()
        ),
        None,
    )
    label, small = (
        ImageFont.truetype(font_path, size)
        if font_path
        else ImageFont.load_default(size=size)
        for size in (18, 15)
    )

    def text(xy, value, **style):
        if not font_path:
            value = (
                normalize("NFKD", value.replace("€", "EUR").replace("·", "-"))
                .encode("ascii", "ignore")
                .decode()
            )
        draw.text(xy, value, **style)

    def coordinates(x, y):
        return (
            round(left + (x / extent_x + 1) * width / 2),
            round(top + (1 - y / extent_y) * height / 2),
        )

    def number(value, precision):
        return "0" if not value else f"{value:+.{precision}f}".replace(".", ",")

    draw.rectangle((left, top, right, bottom), outline="#344862")
    for step in (-1, -0.5, 0, 0.5, 1):
        x, y = coordinates(extent_x * step, extent_y * step)
        color = "#95A9C3" if not step else "#2D3C53"
        draw.line((x, top, x, bottom), fill=color)
        draw.line((left, y, right, y), fill=color)
        text(
            (x, bottom + 12),
            number(extent_x * step, 1) + " %",
            fill=muted,
            font=small,
            anchor="mt",
        )
        text(
            (left - 10, y),
            number(extent_y * step, 0) + " €",
            fill=muted,
            font=small,
            anchor="rm",
        )

    for horizontal, vertical, title in (
        (-0.53, 0.88, "Offres performantes"),
        (-0.53, -0.88, "Offres acquisition"),
        (0.53, -0.88, "Offres à revoir"),
        (0.53, 0.88, "Offres premium"),
    ):
        xy = coordinates(extent_x * horizontal, extent_y * vertical)
        text(xy, title, fill=ink, font=label, anchor="mm")
    text(((left + right) / 2, 525), X_AXIS, fill=ink, font=label, anchor="mm")
    text((12, 12), Y_AXIS, fill=ink, font=label)

    def marker(x, y, color, slot):
        if PROFILE_MARKS[slot] == "square":
            draw.rectangle(
                (x - radius, y - radius, x + radius, y + radius),
                fill=color,
                outline="#101A2B",
            )
        else:
            draw.polygon(
                (
                    (x, y - radius - 2),
                    (x - radius - 1, y + radius),
                    (x + radius + 1, y + radius),
                ),
                fill=color,
                outline="#101A2B",
            )

    for point in points:
        x, y = coordinates(point[X_AXIS], point[Y_AXIS])
        marker(x, y, SHADES[point["Fluide et statut"]], point["Repère"])
    for index, (category, color) in enumerate(SHADES.items()):
        x = 25 + index * 205
        draw.ellipse((x - 5, 565, x + 5, 575), fill=color)
        text((x + 10, 570), category, fill=ink, font=small, anchor="lm")
    marker(856, 570, ink, "Profil 1")
    text((870, 570), "Profil 1", fill=ink, font=small, anchor="lm")
    marker(968, 570, ink, "Profil 2")
    text((982, 570), "Profil 2", fill=ink, font=small, anchor="lm")
    if not points:
        text(
            coordinates(0, extent_y * 0.12),
            "Aucun point calculable pour cette sélection",
            fill=ink,
            font=label,
            anchor="mm",
        )

    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def matrix_filters(workspace, profiles, key):
    plot, controls = st.columns((4, 1.45), gap="large")
    selected = []
    with controls:
        day = st.date_input(
            "Date d’analyse", paris_today(), format="DD/MM/YYYY", key=f"{key}-date"
        )
        market = reference_records(workspace, day)
        for fluid in ("Gaz", "Électricité"):
            st.markdown(f"**{fluid}**")
            kind = "PRVG" if fluid == "Gaz" else "TRVe"
            candidates = {
                str(row["id"]): row["data"]
                for row in profiles
                if family(row["data"]["fluid"]) == fluid
                and row["data"]["option"] != "HSC"
            }
            if not candidates:
                st.caption("Aucun profil compatible avec une référence disponible.")
                continue
            compatible = [
                key
                for key, profile in candidates.items()
                if reference_bill(market, profile, kind)
            ]
            first = None
            for slot, mark in (("Profil 1", "carré"), ("Profil 2", "triangle")):
                options = (None, *(key for key in candidates if key != first))
                recommended = next((key for key in compatible if key in options), None)
                choice = st.selectbox(
                    f"{slot} · {mark}",
                    options,
                    index=options.index(recommended),
                    format_func=lambda key, choices=candidates, available=compatible: (
                        choices[key]["name"]
                        + ("" if key in available else " · sans référence")
                        if key
                        else "Aucun profil"
                    ),
                    key=f"{key}-{fluid}-{slot}",
                )
                if slot == "Profil 1":
                    first = choice
                if choice:
                    selected.append((slot, candidates[choice]))
    return plot, day, market, selected


def interactive_profitability(points):
    extent_x = max([5, *(abs(row[X_AXIS]) * 1.18 for row in points)])
    extent_y = max([20, *(abs(row[Y_AXIS]) * 1.22 for row in points)])
    xscale = alt.Scale(domain=[-extent_x, extent_x], nice=False)
    yscale = alt.Scale(domain=[-extent_y, extent_y], nice=False)
    x = alt.X(X_AXIS, type="quantitative", scale=xscale)
    y = alt.Y(Y_AXIS, type="quantitative", scale=yscale)
    backdrop = alt.Chart().transform_aggregate(count="count()")
    origin = backdrop.mark_rule(strokeDash=[4, 4], color="#8296B0")
    quadrants = [
        backdrop.mark_text(color="#EDF4FF", fontSize=13).encode(
            x=alt.XDatum(left * extent_x, scale=xscale),
            y=alt.YDatum(top * extent_y, scale=yscale),
            text=alt.value(label),
        )
        for left, top, label in (
            (-0.52, 0.87, "Offres performantes"),
            (-0.52, -0.87, "Offres acquisition"),
            (0.52, -0.87, "Offres à revoir"),
            (0.52, 0.87, "Offres premium"),
        )
    ]
    dots = (
        alt.Chart()
        .mark_point(filled=True, size=130)
        .encode(
            x=x,
            y=y,
            color=alt.Color(
                "Fluide et statut:N",
                scale=alt.Scale(domain=list(SHADES), range=list(SHADES.values())),
                legend=alt.Legend(orient="bottom"),
            ),
            shape=alt.Shape(
                "Repère:N",
                scale=alt.Scale(
                    domain=list(PROFILE_MARKS), range=list(PROFILE_MARKS.values())
                ),
                legend=alt.Legend(orient="bottom"),
            ),
            tooltip=[
                "Offre:N",
                "Grille:N",
                "Profil:N",
                alt.Tooltip(X_AXIS, type="quantitative", format=".2f"),
                alt.Tooltip(Y_AXIS, type="quantitative", format=".2f"),
                alt.Tooltip("Taux de marge brute (%):Q", format=".2f"),
            ],
        )
    )
    return alt.layer(
        origin.encode(x=alt.XDatum(0, scale=xscale)),
        origin.encode(y=alt.YDatum(0, scale=yscale)),
        *quadrants,
        dots,
        data=alt.InlineData(values=points),
    ).properties(height=675)


def profitability_spec(points):
    with alt.data_transformers.enable("default", consolidate_datasets=False):
        return interactive_profitability(points).to_dict()


def profitability_page(records, workspace, profiles):
    plot, day, market, selected = matrix_filters(workspace, profiles, "profitability")
    with plot:
        st.caption("Marge brute", help=GROSS_MARGIN_HELP)
        if not selected:
            st.image(profitability_chart([]), width="stretch")
            st.info(
                "Sélectionnez un profil gaz ou électricité pour afficher la matrice."
            )
            return
        shared = workspace.list("shared_cost")
        market_schedules = {
            fluid: shared_snapshot(shared, fluid, day.isoformat(), {})
            for fluid in FLUIDS
        }
        settings = {
            fluid: (
                fixed_defaults(workspace, fluid),
                next(iter(workspace.list(key)), {}).get("data", {}).get("formulas"),
            )
            for fluid, key in (("Gaz", "gas_ttc"), ("Électricité", "electric_ttc"))
        }
        points, omitted = profitability_points(
            records,
            selected,
            market,
            settings,
            market_schedules,
            day.isoformat(),
        )
        if points:
            st.vega_lite_chart(spec=profitability_spec(points), width="stretch")
        else:
            st.image(profitability_chart([]), width="stretch")
        if points:
            st.caption(
                f"{len(points)} point(s) calculable(s). Chaque point représente une grille et un profil. "
                "Les barèmes de marché complètent les coûts de réseau absents de la grille."
            )
        else:
            st.info(
                "Aucune grille ne réunit les prix, les coûts et la référence nécessaires pour ces profils."
            )
        if omitted:
            with st.expander(f"Données écartées · {len(omitted)}", expanded=not points):
                st.caption(
                    "Une ligne par couple grille et profil. Une option absente peut correspondre à un choix tarifaire volontaire."
                )
                st.dataframe(
                    omitted,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "À vérifier": st.column_config.TextColumn(width="large")
                    },
                )
