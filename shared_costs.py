"""Barèmes communs, datés et copiés dans les nouvelles grilles."""

from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from domain import DIMENSIONS, HSC_PERIODS, paris_today, price
from tax_schedules import CTA_FIELDS, TURPE_CTA, VAT_FIELDS

COSTS = {
    "TURPE": {
        "network_fixed": "Fixe (€/an)",
        "network_base": "Base (€/MWh)",
        "network_hp": "HP (€/MWh)",
        "network_hc": "HC (€/MWh)",
    },
    "Accise électricité": {"excise": "Accise (€/MWh)"},
    "Accise gaz": {"excise": "Accise (€/MWh)"},
    "Capacité": {"capacity": "Garantie de capacité (€/MWh)"},
}

COSTS.update(CTA_FIELDS)
COSTS.update({f"TVA {fluid}": VAT_FIELDS for fluid in ("électricité", "gaz")})

COSTS["TURPE"].update(
    {f"network_{key}": f"{label} (€/MWh)" for key, label in HSC_PERIODS.items()}
)


GAS_NETWORK = {
    "ATRT": {"atrt": "ATRT variable (€/kWh)", "atrt_fixed": "ATRT fixe (€/an)"},
    "ATRD": {
        "atrd_fixed": "ATRD fixe (€/an)",
        "atrd_variable": "ATRD variable (€/MWh)",
    },
}


def shared_snapshot(entries, fluid, day, selections):
    kinds = (
        (
            "TURPE",
            "Accise électricité",
            "Capacité",
            "CTA électricité",
            "TVA électricité",
        )
        if fluid == "Électricité"
        else ("Accise gaz", "ATRT", "ATRD", "CTA gaz", "TVA gaz")
    )
    result = {}
    for kind in kinds:
        options = [item["data"] for item in entries if item["data"]["kind"] == kind]
        chosen = selections.get(kind)
        options = (
            [item for item in options if item["date"] == chosen]
            if chosen
            else [item for item in options if item["date"] <= day]
        )
        if options:
            result[kind] = max(options, key=lambda item: item["date"])
    return result


def shared_prices(snapshot, dimension, option=None):
    values = {}
    if turpe := snapshot.get("TURPE"):
        network = turpe["rows"].get(dimension, {})
        values.update(network)
        if "network_fixed" in network and turpe.get("cta_rate") not in (None, ""):
            values["cta"] = str(
                Decimal(network["network_fixed"]) * Decimal(turpe["cta_rate"]) / 100
            )
    if option in ("T1", "T2"):
        atrt = snapshot.get("ATRT", {}).get("rows", {}).get(f"{option}:{dimension}", {})
        atrd = snapshot.get("ATRD", {}).get("rows", {}).get(option, {})
        values.update(atrt)
        values.update(atrd)
        if "atrd_fixed" in atrd:
            values["network_fixed"] = str(
                Decimal(atrd["atrd_fixed"]) + Decimal(atrt.get("atrt_fixed", "0"))
            )
        if "atrd_variable" in atrd and "atrt" in atrt:
            values["network_base"] = str(
                Decimal(atrd["atrd_variable"]) + Decimal(atrt["atrt"]) * 1000
            )
    for key in (
        "Accise électricité",
        "Accise gaz",
        "Capacité",
        "TVA électricité",
        "TVA gaz",
    ):
        if key in snapshot:
            values.update(snapshot[key]["values"])
    return values


def market_date(record):
    return st.date_input(
        "Date d’effet",
        date.fromisoformat(record["data"]["date"]) if record else paris_today(),
        disabled=bool(record),
        format="DD/MM/YYYY",
    ).isoformat()


def shared_settings(workspace, persist, kind, record=None):
    if kind == "TURPE":
        st.caption(
            "La gestion, le comptage et les coefficients de soutirage alimentent le calcul de la CTA."
        )
    day = market_date(record)
    key = f"{kind}:{day}"
    previous = record or workspace.get("shared_cost", key)
    current = previous["data"] if previous else {}
    labels = COSTS[kind]
    with st.form(f"shared-{key}-{previous['revision'] if previous else 0}"):
        if kind == "TURPE":
            st.markdown("**Sources CTA · basse tension**")
            sources = {}
            for offset in range(0, len(TURPE_CTA), 3):
                for column, (field, label) in zip(
                    st.columns(3), list(TURPE_CTA.items())[offset : offset + 3]
                ):
                    sources[field] = column.text_input(
                        label, current.get("cta_sources", {}).get(field, "")
                    )
            st.markdown("**Tarifs par puissance**")
            frame = pd.DataFrame(
                [
                    {
                        "Puissance": dim,
                        **{
                            field: current.get("rows", {}).get(dim, {}).get(field, "")
                            for field in labels
                        },
                    }
                    for dim in DIMENSIONS["Base"]
                ]
            )
            output = st.data_editor(
                frame,
                hide_index=True,
                disabled=["Puissance"],
                column_config={
                    field: st.column_config.TextColumn(label)
                    for field, label in labels.items()
                },
                key=f"shared-table-{key}",
            )
        else:
            values = {
                field: st.text_input(label, current.get("values", {}).get(field, ""))
                for field, label in labels.items()
            }
        if st.form_submit_button("Enregistrer le barème", type="primary"):

            def save():
                data = {"kind": kind, "date": day}
                if kind == "TURPE":
                    if current.get("cta_rate") not in (None, ""):
                        data["cta_rate"] = current["cta_rate"]
                    data["cta_sources"] = {
                        field: price(value)
                        for field, value in sources.items()
                        if value.strip()
                    }
                    rows = {}
                    for row in output.to_dict("records"):
                        populated = {
                            field: row[field]
                            for field in labels
                            if not pd.isna(row[field]) and str(row[field]).strip()
                        }
                        if populated:
                            if not {
                                "network_fixed",
                                "network_base",
                                "network_hp",
                                "network_hc",
                            } <= set(populated):
                                raise ValueError(
                                    f"{row['Puissance']} kVA · complétez les quatre montants de la ligne."
                                )
                            rows[row["Puissance"]] = {
                                field: price(value)
                                for field, value in populated.items()
                            }
                    if not rows:
                        raise ValueError("Renseignez au moins une puissance.")
                    data["rows"] = rows
                else:
                    data["values"] = {
                        field: price(value) for field, value in values.items()
                    }
                for field, value in data.get("values", {}).items():
                    if "%" in labels[field] and Decimal(value) > 100:
                        raise ValueError(
                            f"{labels[field]} · Saisissez un taux entre 0 et 100 %."
                        )
                workspace.put(
                    "shared_cost", key, data, previous["revision"] if previous else None
                )

            persist(save)


def gas_network_settings(workspace, persist, kind, record=None):
    day = market_date(record)
    key = f"{kind}:{day}"
    old = record or workspace.get("shared_cost", key)
    rows = old["data"].get("rows", {}) if old else {}
    dimensions = (
        tuple(f"{opt}:{zone}" for opt in ("T1", "T2") for zone in DIMENSIONS[opt])
        if kind == "ATRT"
        else ("T1", "T2")
    )
    fields = GAS_NETWORK[kind]
    with st.form(f"gas-network-{key}-{old['revision'] if old else 0}"):
        edited = st.data_editor(
            pd.DataFrame(
                [
                    {
                        "Palier": dim,
                        **{field: rows.get(dim, {}).get(field, "") for field in fields},
                    }
                    for dim in dimensions
                ]
            ),
            disabled=["Palier"],
            hide_index=True,
            column_config={
                field: st.column_config.TextColumn(label)
                for field, label in fields.items()
            },
            key=f"gas-table-{key}",
        )
        if st.form_submit_button("Enregistrer l’acheminement gaz", type="primary"):

            def save():
                values = {}
                for row in edited.to_dict("records"):
                    present = {
                        field: price(value)
                        for field in fields
                        if not pd.isna(value := row[field]) and str(value).strip()
                    }
                    if present:
                        values[row["Palier"]] = present
                if not values:
                    raise ValueError("Renseignez au moins une ligne.")
                workspace.put(
                    "shared_cost",
                    key,
                    {"kind": kind, "date": day, "rows": values},
                    old["revision"] if old else None,
                )

            persist(save)


def variable_market_settings(workspace, persist, fluid, field, label, record=None):
    day = market_date(record)
    key = f"{fluid}:{day}"
    old = record or workspace.get("market_costs", key)
    current = old["data"]["values"] if old else {}
    with st.form(f"market-costs-{key}-{field}-{old['revision'] if old else 0}"):
        amount = st.text_input(f"{label} (€/MWh)", current.get(field, ""))
        if st.form_submit_button("Enregistrer", type="primary"):
            persist(
                lambda: workspace.put(
                    "market_costs",
                    key,
                    {
                        "fluid": fluid,
                        "date": day,
                        "values": {**current, field: price(amount)},
                    },
                    old["revision"] if old else None,
                )
            )


def market_defaults(entries, fluid, day):
    values = {}
    for entry in sorted(
        (
            item["data"]
            for item in entries
            if item["data"]["fluid"] == fluid and item["data"]["date"] <= day
        ),
        key=lambda entry: entry["date"],
    ):
        values.update(
            {key: value for key, value in entry["values"].items() if key != "cre"}
        )
    return values
