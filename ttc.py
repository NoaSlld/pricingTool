"""Calcul TTC configurable pour les lignes d’électricité et de gaz."""

from decimal import Decimal

from domain import (
    HSC_PERIODS,
    PRICE_LABELS,
    apply_batch,
    decimal_value,
    price,
    price_fields,
    target_row,
    tariff_rows,
)
from formulas import default_formulas, evaluate, parse_formula
from shared_costs import shared_prices
from tax_schedules import calculated_cta

AMOUNTS = {
    "network_fixed": "TURPE fixe (€/an)",
    "cta": "CTA (€/an)",
    "network_base": "TURPE variable Base (€/MWh)",
    "network_hp": "TURPE variable HP (€/MWh)",
    "network_hc": "TURPE variable HC (€/MWh)",
    "excise": "Accise (€/MWh)",
    "vat_fixed": "TVA abonnement (%)",
    "vat_energy": "TVA énergie (%)",
}
RULES = {
    "fixed": {"supply": "Abonnement HTT", "network": "TURPE fixe", "levy": "CTA"},
    "energy": {
        "supply": "Fourniture HTT",
        "network": "TURPE variable",
        "levy": "Accise",
    },
}
TTC_SOURCES = {
    "abo_ttc": "abo_htt",
    "energy_ttc": "energy_htt",
    "hc_ttc": "hc_htt",
    **{f"{key}_ttc": f"{key}_htt" for key in HSC_PERIODS},
}


SOLD_HTT = "sold_htt"


def sold_policy(fluid, previous=None):
    """Le réseau est déjà compris dans le prix HTT vendu."""
    items = ["supply", "levy"] if fluid == "Électricité" else ["supply"]
    previous_values = (previous or {}).get("values", {})
    values = {
        **dict.fromkeys(AMOUNTS, "0"),
        "vat_fixed": previous_values.get("vat_fixed", "20"),
        "vat_energy": previous_values.get("vat_energy", "20"),
    }
    return {
        "basis": SOLD_HTT,
        "values": values,
        "rules": {group: {"included": items, "taxable": items} for group in RULES},
        "formulas": (previous or {}).get("formulas") or default_formulas(fluid),
    }


def standard_policy(fluid, previous=None, fta=None):
    policy = sold_policy(fluid, previous)
    policy["formulas"] = default_formulas(fluid)
    policy["formulas"]["fixed"]["htva"] = "HTT + CTA"
    policy["formulas"]["energy"]["htva"] = "HTT + ACCISE"
    policy["cta_schedule"] = (previous or {}).get("cta_schedule", {})
    policy["fta"] = fta or (previous or {}).get("fta") or "CU0"
    policy["standard2026"] = True
    return policy


def line_fta(policy, dimension):
    return policy.get("fta_by_power", {}).get(str(dimension), policy.get("fta", "CU0"))


def network_field(option, field):
    if field == "abo_ttc":
        return "network_fixed"
    if option == "HP/HC":
        return "network_hc" if field == "hc_ttc" else "network_hp"
    if option == "HSC":
        return f"network_{field.removesuffix('_ttc')}"
    return "network_base"


def formula_bill(row, policy, field, taxes=None, htt_override=None):
    fixed = field == "abo_ttc"
    group = "fixed" if fixed else "energy"
    factor = 1 if fixed else 1000
    expressions = policy["formulas"][group]
    names = set().union(
        *(parse_formula(expressions[stage], stage)[1] for stage in ("htva", "ttc"))
    )
    shared = shared_prices(policy.get("shared", {}), row["dimension"], row["option"])
    if fixed and policy.get("standard2026"):
        fta = line_fta(policy, row["dimension"])
        category = (
            row["option"]
            if row["option"] in ("T1", "T2")
            else f"{fta}:{row['dimension']}"
        )
        configured = policy.get("cta_override", {}).get(category)
        if configured in (None, ""):
            configured = calculated_cta(
                policy.get("shared", {}), row["option"], row["dimension"], fta
            )
        if configured in (None, ""):
            configured = policy.get("cta_schedule", {}).get(category)
        if configured not in (None, ""):
            shared["cta"] = configured
        elif row["option"] in ("T1", "T2") or fta != "CU0":
            shared.pop("cta", None)
    network = network_field(row["option"], field)
    levy_variable = "CTA" if fixed else "ACCISE"
    levy_key = "cta" if fixed else "excise"
    if (
        levy_variable in names
        and levy_key not in shared
        and not policy.get("allow_tax_inputs")
        and taxes is None
    ):
        raise ValueError(f"{levy_variable} manquante pour cette ligne.")
    if "RESEAU" in names and network not in shared:
        raise ValueError("Barème de réseau manquant pour cette ligne.")
    values = {**policy["values"], **shared, **policy.get("vat_override", {})}
    htt = (
        decimal_value(row[TTC_SOURCES[field]] if htt_override is None else htt_override)
        * factor
    )
    tax_key = "fixed_tax" if fixed else "unit_tax"
    rate_key = "vat_fixed" if fixed else "vat_energy"
    levy = decimal_value(taxes[tax_key] if taxes is not None else values[levy_key])
    inputs = {
        "HTT": htt,
        "CTA": levy if fixed else 0,
        "ACCISE": 0 if fixed else levy,
        "RESEAU": values.get(network, 0),
        "TAUX_TVA": decimal_value(
            taxes[rate_key] if taxes is not None else values[rate_key]
        )
        / 100,
    }
    htva = evaluate(expressions["htva"], "htva", inputs)
    ttc = evaluate(expressions["ttc"], "ttc", dict(inputs, HTVA=htva))
    return htt / factor, htva / factor, ttc / factor


def billing_parts(row, policy, field, taxes=None):
    if policy.get("formulas"):
        htt, htva, ttc = formula_bill(row, policy, field, taxes)
        return ttc, Decimal(0), Decimal(0), htva - htt
    fixed = field == "abo_ttc"
    group = "fixed" if fixed else "energy"
    network = network_field(row["option"], field)
    levy_key = "fixed_tax" if fixed else "unit_tax"
    rate_key = "vat_fixed" if fixed else "vat_energy"
    values = {
        **policy["values"],
        **shared_prices(policy.get("shared", {}), row["dimension"], row["option"]),
    }
    rule = policy["rules"][group]
    levy_name = "cta" if fixed else "excise"
    if "levy" in rule["included"] and policy.get("basis") == SOLD_HTT and taxes is None:
        shared = shared_prices(
            policy.get("shared", {}), row["dimension"], row["option"]
        )
        if levy_name not in shared and not policy.get("allow_tax_inputs"):
            raise ValueError(
                f"{'CTA' if fixed else 'Accise'} manquante pour cette ligne."
            )
    levy = decimal_value(taxes[levy_key] if taxes is not None else values[levy_name])
    if row["option"] in ("T1", "T2") and "network" in rule["included"]:
        required = (
            "atrd_fixed" in values
            if fixed
            else {"atrd_variable", "atrt"} <= values.keys()
        )
        if not required:
            raise ValueError(
                "Barème ATRD ou ATRT manquant pour cette catégorie et cette zone."
            )
    if network not in values and "network" in rule["included"]:
        raise ValueError(f"TURPE manquant pour la plage {field}.")
    network_value = decimal_value(values.get(network, 0))
    if not fixed:
        levy /= 1000
        network_value /= 1000
    amounts = {
        "supply": decimal_value(row[TTC_SOURCES[field]]),
        "network": network_value,
        "levy": levy,
    }
    subtotal = sum(amounts[item] for item in rule["included"])
    taxable = sum(amounts[item] for item in rule["taxable"])
    rate = (
        decimal_value(taxes[rate_key] if taxes is not None else values[rate_key]) / 100
    )
    return (
        subtotal + taxable * rate,
        subtotal - taxable,
        rate,
        levy if "levy" in rule["included"] else Decimal(0),
    )


def energy_quantities(row, volume, share):
    kwh = decimal_value(volume) * 1000
    hc = kwh * decimal_value(share) / 100 if row["option"] == "HP/HC" else Decimal(0)
    return [("energy_ttc", kwh - hc), ("hc_ttc", hc)] if hc else [("energy_ttc", kwh)]


def annual_taxes(row, volume, share, policy):
    vat = levies = Decimal(0)
    for field, quantity in [
        ("abo_ttc", Decimal(1)),
        *energy_quantities(row, volume, share),
    ]:
        if policy.get("formulas"):
            htt, htva, total = formula_bill(row, policy, field)
            vat += (total - htva) * quantity
            levy = htva - htt
        else:
            total, exempt, rate, levy = billing_parts(row, policy, field)
            vat += (total - exempt) * rate / (1 + rate) * quantity
        levies += levy * quantity
    return vat, levies


def calculated_row(row, policy):
    fields = price_fields(row["option"])
    return {
        **row,
        **{
            field: price(billing_parts(row, policy, field)[0])
            for field in TTC_SOURCES
            if field in fields and TTC_SOURCES[field] in row
        },
    }


def automatic_grid(grid):
    return grid.get("ttc_policy") is not None


def apply_tariff_batch(
    offer, grid_ids, operation, value, fields, options=(), dimensions=()
):
    pricing_change = operation in ("variation", "absolute_delta", "absolute_value")
    selected = {
        grid["id"]
        for grid in offer["grids"]
        if pricing_change
        and grid["id"] in grid_ids
        and automatic_grid(grid)
        and any(target_row(row, options, dimensions) for row in tariff_rows(grid))
    }
    if selected and any(field.endswith("_ttc") for field in fields):
        raise ValueError(
            "Le TTC des grilles calculées dépend du HTT. Sélectionnez des champs HTT ou retirez les grilles en mode calculé du lot."
        )
    updated = apply_batch(
        offer, grid_ids, operation, value, fields, options, dimensions
    )
    for grid in updated["grids"]:
        if grid["id"] in selected:
            grid["rows"] = [
                calculated_row(row, grid["ttc_policy"])
                if target_row(row, options, dimensions)
                else row
                for row in grid["rows"]
            ]
    return updated


def policy_taxes(policy, row=None):
    values = (
        {
            **policy["values"],
            **shared_prices(policy.get("shared", {}), row["dimension"], row["option"]),
        }
        if row
        else policy["values"]
    )
    return {
        "fixed_tax": values["cta"],
        "unit_tax": values["excise"],
        "vat_fixed": values["vat_fixed"],
        "vat_energy": values["vat_energy"],
    }


def normalize_policy(values, rules):
    numbers = {}
    for key, label in AMOUNTS.items():
        try:
            number = decimal_value(values[key])
            if not 0 <= number <= (100 if key.startswith("vat_") else 1_000_000):
                raise ValueError("La valeur est hors limites.")
        except ValueError as exc:
            raise ValueError(f"{label} · {exc}") from exc
        numbers[key] = format(Decimal(price(number)).normalize(), "f")
    for rule in rules.values():
        if "supply" not in rule["included"] or not set(rule["taxable"]) <= set(
            rule["included"]
        ):
            raise ValueError(
                "Conservez le prix HTT dans le calcul et choisissez une assiette de TVA parmi les composantes ajoutées."
            )
    return {"values": numbers, "rules": rules}


def from_costs(option, dimension, fixed, variable, margin, policy=None, shared=None):
    """Construit le HTT à partir des coûts et des barèmes de la ligne."""
    annual = sum(
        decimal_value(value) for key, value in fixed.items() if key != "fixed_network"
    )
    per_mwh = sum(
        decimal_value(value)
        for key, value in variable.items()
        if key not in ("network", "atrt", "atrd_variable")
    )
    sold = policy and policy.get("basis") == SOLD_HTT
    shared = shared or {}

    def network(field):
        if not sold:
            return Decimal(0)
        key = network_field(option, field)
        if key in shared:
            return decimal_value(shared[key])
        fallback = (
            fixed.get("fixed_network")
            if field == "abo_ttc"
            else variable.get("network")
            if option in ("Base", "T1", "T2")
            else None
        )
        if fallback is None:
            raise ValueError(f"Barème de réseau manquant pour {PRICE_LABELS[field]}.")
        return decimal_value(fallback)

    def htt(field, group, cost):
        formulas = (policy or {}).get("formulas")
        if formulas:
            expression = formulas[group]["htt"]
            needs_network = "RESEAU" in parse_formula(expression, "htt")[1]
            return evaluate(
                expression,
                "htt",
                {
                    "COUT": cost,
                    "RESEAU": network(field) if needs_network else 0,
                    "MARGE": decimal_value(margin),
                },
            )
        return (
            cost + network(field) + (decimal_value(margin) if group == "energy" else 0)
        )

    return {
        "option": option,
        "dimension": dimension,
        "abo_htt": price(htt("abo_ttc", "fixed", annual)),
        **{
            field: price(htt(tax, "energy", per_mwh) / 1000)
            for tax, field in TTC_SOURCES.items()
            if field in price_fields(option) and field != "abo_htt"
        },
    }
