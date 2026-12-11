"""Simulation TTC à partir de trois prix HTT."""

import streamlit as st

from domain import option_dimensions, paris_today
from shared_costs import shared_prices, shared_snapshot
from ttc import formula_bill, standard_policy
from views import formatted_price


def calculator_page(workspace):
    fluid = (
        st.segmented_control(
            "Fluide",
            ("Gaz", "Électricité"),
            default="Électricité",
            key="calculator-fluid",
        )
        or "Électricité"
    )
    a, b, c = st.columns(3)
    day = a.date_input(
        "Date des barèmes", paris_today(), format="DD/MM/YYYY", key="calculator-date"
    )
    if fluid == "Gaz":
        option = b.selectbox("Catégorie", ("T1", "T2"))
        dimension = c.selectbox(
            "Zone", option_dimensions(fluid, option), key=f"calculator-{option}"
        )
        fta = None
    else:
        option = "Base"
        dimension = b.selectbox("Puissance (kVA)", option_dimensions(fluid, option))
        fta = c.selectbox("FTA", ("CU0", "CU4", "MU2", "MU4"), key="calculator-fta")
    a, b, c = st.columns(3)
    amounts = [
        a.number_input(
            "Abonnement HTT (€/an)", min_value=0.0, value=None, format="%.0f"
        ),
        b.number_input(
            "Prix kWh HTT 1", min_value=0.0, value=None, format="%.4f", step=0.0001
        ),
        c.number_input(
            "Prix kWh HTT 2", min_value=0.0, value=None, format="%.4f", step=0.0001
        ),
    ]
    stored = workspace.get("gas_ttc" if fluid == "Gaz" else "electric_ttc", "main")
    policy = standard_policy(fluid, stored["data"] if stored else None, fta)
    policy["shared"] = shared_snapshot(
        workspace.list("shared_cost"), fluid, day.isoformat(), {}
    )
    results, missing = [], []
    labels = ("Abonnement TTC (€/an)", "Prix 1 TTC (€/kWh)", "Prix 2 TTC (€/kWh)")
    for index, (column, label, value) in enumerate(zip(st.columns(3), labels, amounts)):
        fixed = index == 0
        if value is None:
            column.metric(label, "—", border=True)
            continue
        field = "abo_ttc" if fixed else "energy_ttc"
        try:
            htt, htva, ttc = formula_bill(
                {"option": option, "dimension": dimension},
                policy,
                field,
                htt_override=str(value),
            )
        except ValueError as exc:
            missing.append(f"{label} · {exc}")
            column.metric(label, "—", border=True)
            continue
        column.metric(label, formatted_price(ttc, label), border=True)
        tax = "CTA" if fixed else "Accise"
        rate = shared_prices(policy["shared"], dimension, option).get(
            field := "vat_fixed" if fixed else "vat_energy", policy["values"][field]
        )
        unit = "€/an" if fixed else "€/kWh"
        results.append(
            {
                "Tarif": label,
                "HTT": str(htt),
                tax: str(htva - htt),
                "HTVA": str(htva),
                "TVA (%)": str(rate),
                "TTC": str(ttc),
                "Calcul": f"({htt} + {htva - htt}) × (1 + {rate}/100) · {unit}",
            }
        )
    for message in missing:
        st.caption(message)
    if results:
        with st.expander("Calculs et valeurs appliquées"):
            st.dataframe(results, hide_index=True, width="stretch")
