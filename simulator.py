"""Comparaison de deux factures annuelles autour d’une consommation étudiée."""

from collections import defaultdict
from decimal import Decimal

import altair as alt
import pandas as pd
import streamlit as st

from domain import fluid_options, fluids, tariff_rows
from pricing import annual_bill, complete_prices, row_tariffs


def tariff_key(index, field):
    return f"pivot-price-{index}-{field}"


def close_prefill():
    st.session_state.pop("pivot-dialog", None)


@st.dialog("Sélectionner une grille", on_dismiss=close_prefill)
def prefill_dialog(records, index, tax):
    offers = {
        str(item["id"]): item["data"]
        for item in records
        if any(grid["status"] != "Brouillon" for grid in item["data"]["grids"])
    }
    if not offers:
        st.info("Créez une grille dans Offres & grilles.")
        return
    selected = st.selectbox(
        "Offre",
        list(offers),
        format_func=lambda key: f"{offers[key]['name']} · {offers[key]['code']}",
    )
    offer = offers[selected]
    grids = {
        grid["id"]: grid for grid in offer["grids"] if grid["status"] != "Brouillon"
    }
    grid_id = st.selectbox(
        "Grille", list(grids), format_func=lambda key: grids[key]["name"]
    )
    rows = tariff_rows(grids[grid_id])
    option = st.selectbox(
        "Option de la grille", list(dict.fromkeys(row["option"] for row in rows))
    )
    dimensions = {row["dimension"]: row for row in rows if row["option"] == option}
    dimension = st.selectbox("Puissance / zone de la grille", list(dimensions))
    if not complete_prices(dimensions[dimension], tax.lower()):
        st.info(
            "La ligne sélectionnée ne contient pas tous les tarifs nécessaires pour cette base de calcul."
        )
        return
    if st.button("Préremplir la simulation", type="primary"):
        st.session_state["pivot-prefill"] = (
            index,
            offer["fluid"],
            option,
            row_tariffs(dimensions[dimension], tax.lower()),
        )
        close_prefill()
        st.rerun()


def curve_intersection(simulations, share):
    first, second = simulations.values()
    a, b = (annual_bill(0, share, *tariffs)[2] for tariffs in (first, second))
    slope_a, slope_b = (
        annual_bill(1, share, *tariffs)[1] for tariffs in (first, second)
    )
    if slope_a == slope_b:
        return None, a == b
    volume = (b - a) / (slope_a - slope_b)
    return ((volume, a + slope_a * volume) if volume >= 0 else None), False


def plot_curves(simulations, share, center, profiles):
    low, high = (
        (center / 2, center * Decimal("1.5")) if center else (Decimal(0), Decimal(1))
    )
    lanes, points = [], []
    for name, tariffs in simulations.items():
        for volume in (low, high):
            lanes.append(
                {
                    "Simulation": name,
                    "Consommation": float(volume),
                    "Facture": float(annual_bill(volume, share, *tariffs)[2]),
                }
            )
        for profile in profiles:
            volume = Decimal(profile["volume"])
            if low <= volume <= high:
                points.append(
                    {
                        "Profil": profile["name"],
                        "Simulation": name,
                        "Consommation": float(volume),
                        "Facture": float(annual_bill(volume, share, *tariffs)[2]),
                    }
                )
    x = alt.X(
        "Consommation:Q",
        title="Consommation annuelle (MWh)",
        scale=alt.Scale(domain=[float(low), float(high)], nice=False),
    )
    y = alt.Y("Facture:Q", title="Facture annuelle (€)", scale=alt.Scale(zero=False))
    color = alt.Color(
        "Simulation:N",
        scale=alt.Scale(domain=list(simulations), range=["#54DDBC", "#B4A4FF"]),
        legend=alt.Legend(title=None, orient="top"),
    )
    line = (
        alt.Chart(pd.DataFrame(lanes))
        .mark_line(strokeWidth=2.7)
        .encode(x=x, y=y, color=color)
    )
    guide = (
        alt.Chart(pd.DataFrame({"Consommation": [float(center)]}))
        .mark_rule(color="#9BAEC9", strokeDash=[4, 4])
        .encode(x=x)
    )
    chart = line + guide
    if points:
        markers = (
            alt.Chart(pd.DataFrame(points))
            .mark_point(filled=True, size=115)
            .encode(
                x=x,
                y=y,
                color=color,
                tooltip=[
                    "Profil:N",
                    "Simulation:N",
                    alt.Tooltip("Consommation:Q", format=".3f"),
                    alt.Tooltip("Facture:Q", format=".2f"),
                ],
            )
        )
        chart = chart + markers
    crossing, identical = curve_intersection(simulations, share)
    if crossing:
        volume, bill = crossing
        if low <= volume <= high:
            chart += (
                alt.Chart(
                    pd.DataFrame(
                        [{"Consommation": float(volume), "Facture": float(bill)}]
                    )
                )
                .mark_point(
                    shape="diamond",
                    filled=True,
                    color="#F6D878",
                    size=165,
                )
                .encode(x=x, y=y, tooltip=["Consommation:Q", "Facture:Q"])
            )
        st.caption(
            f"Intersection · {volume:.3f} MWh/an · {bill:.2f} €/an"
            + (" · hors du zoom" if not low <= volume <= high else "")
        )
    elif identical:
        st.caption("Les deux courbes sont confondues.")
    else:
        st.caption(
            "Les courbes ne se croisent pas pour une consommation positive ou nulle."
        )
    st.altair_chart(chart.properties(height=465), width="stretch")
    st.caption(
        "Le tableau du graphique donne les points qui tracent chaque ligne, le repère vertical de consommation étudiée et les points des profils visibles. Le tableau récapitulatif en bas donne la facture à la consommation étudiée et pour chaque profil."
    )
    outside = [
        profile["name"]
        for profile in profiles
        if not low <= Decimal(profile["volume"]) <= high
    ]
    if outside:
        st.caption("Profils hors de la plage affichée · " + ", ".join(outside))


def simulator(records, profiles):
    if pending := st.session_state.pop("pivot-prefill", None):
        index, fluid, option, amounts = pending
        st.session_state.update({"pivot-fluid": fluid, "pivot-option": option})
        for field, value in enumerate(amounts):
            if value is not None:
                st.session_state[tariff_key(index, field)] = float(value)

    a, b, c, d = st.columns((1, 1, 1.65, 1.1))
    with a:
        fluid = st.selectbox("Fluide", fluids(), key="pivot-fluid")
    with b:
        tax = st.selectbox("Base de calcul", ("TTC", "HTT"), key="pivot-basis")
    with c:
        volume = Decimal(
            str(
                st.number_input(
                    "Consommation étudiée (MWh/an)",
                    0.0,
                    1_000_000.0,
                    4.5,
                    format="%.3f",
                )
            )
        )
    options = tuple(option for option in fluid_options(fluid) if option != "HSC")
    if not options:
        st.info("Le pivot couvre les options Base, HP/HC et gaz.")
        return
    if st.session_state.get("pivot-option") not in options:
        st.session_state["pivot-option"] = options[0]
    with d:
        option = st.selectbox("Option tarifaire", options, key="pivot-option")
    choices = {
        str(item["id"]): item["data"]
        for item in profiles
        if item["data"]["fluid"] == fluid
    }
    selected = st.multiselect(
        "Profils à placer sur le graphique",
        list(choices),
        format_func=lambda key: (
            f"{choices[key]['name']} · {choices[key]['volume']} MWh"
        ),
    )
    if not choices:
        st.caption("Créez des profils dans Paramètres → Profils clients.")
    groups = defaultdict(list)
    for key in selected:
        profile = choices[key]
        share = Decimal(profile["hc_share"]) if option == "HP/HC" else Decimal(0)
        groups[share].append(profile)
    if not groups:
        share = (
            Decimal(
                st.slider("Part d’heures creuses (%)", 0, 100, 40, key="pivot-share")
            )
            if option == "HP/HC"
            else Decimal(0)
        )
        groups[share] = []

    simulations = {}
    for index, column in enumerate(st.columns(2)):
        name = f"Simulation {index + 1}"
        with column, st.container(border=True):
            st.markdown(f"**{name}**")
            st.button(
                "Sélectionner une grille",
                key=f"pivot-import-{index}",
                on_click=lambda target=index: st.session_state.update(
                    {"pivot-dialog": target}
                ),
            )
            labels = (
                f"Abonnement {tax} (€/an)",
                f"{'Heures pleines' if option == 'HP/HC' else 'Consommation'} {tax} (€/kWh)",
                f"Heures creuses {tax} (€/kWh)",
            )
            amounts = []
            for field, label in enumerate(labels[: 3 if option == "HP/HC" else 2]):
                key = tariff_key(index, field)
                if key not in st.session_state:
                    st.session_state[key] = (120.0, 0.2, 0.15)[field]
                amount = st.number_input(
                    label,
                    min_value=0.0,
                    max_value=1_000_000.0,
                    step=1.0 if field == 0 else 0.0001,
                    format="%.0f" if field == 0 else "%.4f",
                    key=key,
                )
                amounts.append(Decimal(str(amount)))
            simulations[name] = (
                (*amounts, None) if len(amounts) == 2 else tuple(amounts)
            )

    if (target := st.session_state.get("pivot-dialog")) is not None:
        prefill_dialog(records, target, tax)

    st.subheader("Facture selon la consommation")
    if selected:
        st.caption(f"Les profils utilisent les tarifs simulés pour {fluid} · {option}.")
    totals = []
    for share, group in sorted(groups.items()):
        if option == "HP/HC":
            st.markdown(f"**{share.normalize():f} % d’heures creuses**")
        plot_curves(simulations, share, volume, group)
        for label, consumption in [
            ("Consommation étudiée", volume),
            *((p["name"], Decimal(p["volume"])) for p in group),
        ]:
            for name, tariffs in simulations.items():
                _, _, total = annual_bill(consumption, share, *tariffs)
                totals.append(
                    {
                        "Profil": label,
                        "Consommation (MWh/an)": float(consumption),
                        "Part HC (%)": float(share),
                        "Simulation": name,
                        "Facture annuelle (€)": float(round(total, 2)),
                    }
                )
    st.dataframe(totals, hide_index=True, width="stretch")
