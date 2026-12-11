"""Coûts fixes transverses et préparation de la rentabilité."""

from decimal import Decimal

import streamlit as st

from domain import decimal_value
from shared_costs import shared_prices

LABELS = {
    "management": "Coût de gestion",
    "supplier": "Rémunération fournisseur",
    "bad_debt": "Bad debt",
    "irrecoverable": "Irrécouvrables",
    "investment": "Investissement bad debt",
}
DEFAULTS = {
    "management": "42.00",
    "supplier": "7.80",
    "bad_debt": "42.00",
    "investment": "-20.00",
}
GAS_LABELS = {
    "investment_t1": "Investissement bad debt T1",
    "investment_t2": "Investissement bad debt T2",
    "management": "Coût de gestion",
    "supplier": "Rémunération fournisseur",
    "irrecoverable_t1": "Irrécouvrables T1",
    "irrecoverable_t2": "Irrécouvrables T2",
    "bad_debt_t1": "Bad debt T1",
    "bad_debt_t2": "Bad debt T2",
}


def fixed_defaults(workspace, fluid="Électricité"):
    kind = "management_costs_gas" if fluid == "Gaz" else "management_costs"
    record = next(iter(workspace.list(kind)), None)
    saved = dict(record["data"]) if record else {}
    legacy = saved.pop("refaction", None)
    if legacy is not None:
        saved.setdefault("supplier", legacy)
    return {**(DEFAULTS if fluid != "Gaz" else {}), **saved}


def fixed_settings(workspace, persist, fluid="Électricité"):
    kind = "management_costs_gas" if fluid == "Gaz" else "management_costs"
    record = next(iter(workspace.list(kind)), None)
    defaults = fixed_defaults(workspace, fluid)
    labels = GAS_LABELS if fluid == "Gaz" else LABELS
    with st.form(f"{kind}-{record['revision'] if record else 0}"):
        fields = {}
        columns = st.columns(2)
        for index, (key, label) in enumerate(labels.items()):
            with columns[index % 2]:
                fields[key] = st.text_input(
                    f"{label} (€/client/an)", defaults.get(key, "")
                )
        if st.form_submit_button("Enregistrer les coûts fixes", type="primary"):

            def save():
                values = {
                    key: decimal_value(value)
                    for key, value in fields.items()
                    if value.strip()
                }
                if any(abs(value) > 1_000_000 for value in values.values()):
                    raise ValueError("Les coûts fixes sont limités à ±1 000 000 €.")
                workspace.put(
                    kind,
                    "main",
                    {key: format(value, "f") for key, value in values.items()},
                    record["revision"] if record else None,
                )

            persist(save)


def line_costs(grid, row, share, defaults, *, atrt_weighted=None):
    source = grid.get("components", {}).get(f"{row['option']} · {row['dimension']}")
    if not source:
        return None
    result = {group: dict(values) for group, values in source.items()}
    for key, value in fixed_for_option(defaults, row["option"]).items():
        result["fixed"].setdefault(key, value)
    shared = shared_prices(
        grid.get("shared_costs", {}), row["dimension"], row["option"]
    )
    for field, key in (("fixed_tax", "cta"), ("unit_tax", "excise")):
        if key in shared:
            result["taxes"][field] = shared[key]
    if "capacity" in shared:
        result["variable"]["capacity"] = shared["capacity"]
    if row["option"] in ("T1", "T2"):
        result["variable"].pop("atrt", None)
        result["variable"].pop("atrd_variable", None)
    if atrt_weighted and row["option"] in ("T1", "T2"):
        if "atrd_variable" not in shared:
            raise ValueError("Renseignez l’ATRD variable avant de pondérer l’ATRT.")
        atrt = decimal_value(atrt_weighted)
        if atrt < 0:
            raise ValueError("L’ATRT pondéré doit être positif ou nul.")
        shared["network_base"] = str(decimal_value(shared["atrd_variable"]) + atrt)
    if "network_fixed" in shared:
        result["fixed"]["fixed_network"] = shared["network_fixed"]
    if row["option"] == "HP/HC" and "network_hp" in shared and "network_hc" in shared:
        ratio = Decimal(str(share)) / 100
        result["variable"]["network"] = str(
            Decimal(shared["network_hp"]) * (1 - ratio)
            + Decimal(shared["network_hc"]) * ratio
        )
    elif "network_base" in shared:
        result["variable"]["network"] = shared["network_base"]
    return consolidate_origins(result)


def component_defaults(workspace, fluid):
    defaults = {"fixed": dict(fixed_defaults(workspace, fluid)), "variable": {}}
    entry = next(
        (
            item["data"]
            for item in workspace.list("component_defaults")
            if item["id"] == fluid
        ),
        {},
    )
    for group, values in defaults.items():
        values.update(
            {
                key: value
                for key, value in entry.get(group, {}).items()
                if key not in values
            }
        )
    return defaults


def component_settings(workspace, persist):
    from advanced import FIXED, VARIABLE

    flu = st.selectbox("Fluide", ("Électricité", "Gaz"))
    entry = next(
        (item for item in workspace.list("component_defaults") if item["id"] == flu),
        None,
    )
    current = component_defaults(workspace, flu)
    with st.form(f"defaults-{flu}-{entry['revision'] if entry else 0}"):
        inputs = {}
        for column, group, labels in zip(
            st.columns(2), ("fixed", "variable"), (FIXED, VARIABLE[flu])
        ):
            with column:
                for key, label in labels.items():
                    if (group == "fixed" and key in LABELS) or (
                        flu == "Électricité"
                        and key in ("fixed_network", "network", "capacity")
                    ):
                        continue
                    inputs.setdefault(group, {})[key] = st.text_input(
                        f"{label} · {'€/an' if group == 'fixed' else '€/MWh'}",
                        current[group].get(key, ""),
                    )
        if st.form_submit_button("Enregistrer les valeurs par défaut", type="primary"):

            def save():
                values = {
                    group: {
                        key: format(decimal_value(value), "f")
                        for key, value in fields.items()
                        if value.strip()
                    }
                    for group, fields in inputs.items()
                }
                workspace.put(
                    "component_defaults",
                    flu,
                    values,
                    entry["revision"] if entry else None,
                )

            persist(save)


def consolidate_origins(components):
    variables = components.get("variable", {})
    legacy = [
        variables.pop(key)
        for key in ("go_fr", "go_local", "go_gas", "go_bio_fr")
        if key in variables
    ]
    if legacy and "origin" not in variables:
        variables["origin"] = str(sum(Decimal(value) for value in legacy))
    return components


def fixed_for_option(template, option):
    selected = {
        key: value
        for key, value in template.items()
        if not key.endswith(("_t1", "_t2"))
    }
    for key in ("irrecoverable", "bad_debt", "investment"):
        if (value := template.get(f"{key}_{option.lower()}")) is not None:
            selected[key] = value
    return selected
