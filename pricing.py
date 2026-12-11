"""Calculs de simulation et validation des données V2."""

from decimal import Decimal

from domain import decimal_value, fluid_options, option_dimensions
from formulas import gross_margin

MARGIN_FIELDS = {
    "planned_revenue": "Revenu théorique HT (€)",
    "planned_cost": "Coût théorique HT (€)",
    "actual_revenue": "Revenu réalisé HT (€)",
    "actual_cost": "Coût réalisé HT (€)",
}


def bounded_decimal(value, label, minimum, maximum):
    result = decimal_value(value)
    if not minimum <= result <= maximum:
        raise ValueError(f"{label} doit être compris entre {minimum} et {maximum}.")
    return result


def validate_profile(profile):
    if not profile["name"].strip():
        raise ValueError("Renseignez le nom du profil.")
    if profile["option"] not in fluid_options(profile["fluid"]):
        raise ValueError("Option incompatible avec le fluide.")
    if profile["dimension"] not in option_dimensions(
        profile["fluid"], profile["option"]
    ):
        raise ValueError("Puissance ou zone incompatible avec l’option.")
    bounded_decimal(profile["volume"], "La consommation annuelle", 0, 1_000_000)
    share = bounded_decimal(profile["hc_share"], "La part HP/HC", 0, 100)
    if profile["option"] != "HP/HC" and share:
        raise ValueError("La part HC s’applique aux profils HP/HC.")


def margin_input(period, entries):
    amounts = {
        field: format(
            bounded_decimal(value, MARGIN_FIELDS[field], 0, 1_000_000_000_000), "f"
        )
        for field, value in entries.items()
        if value.strip()
    }
    if not amounts:
        return {}
    if not period.strip():
        raise ValueError("Précisez la période à laquelle se rapportent les montants.")
    for kind in ("planned", "actual"):
        if (f"{kind}_revenue" in amounts) != (f"{kind}_cost" in amounts):
            raise ValueError(
                "Renseignez ensemble le revenu et le coût pour chaque marge."
            )
    return {"period": period.strip(), **amounts}


def margin_value(grid, kind):
    entry = grid.get("margin", {})
    if f"{kind}_revenue" not in entry:
        return None
    return Decimal(entry[f"{kind}_revenue"]) - Decimal(entry[f"{kind}_cost"])


def annual_bill(volume_mwh, hc_share, subscription, hp, hc=None):
    """Abonnement annuel et consommation répartie entre HP et HC."""
    total_kwh = decimal_value(volume_mwh) * 1000
    share = decimal_value(hc_share) / 100 if hc is not None else Decimal(0)
    variable = total_kwh * (
        decimal_value(hp) * (1 - share) + decimal_value(hc or 0) * share
    )
    fixed = decimal_value(subscription)
    return fixed, variable, fixed + variable


def row_tariffs(row, tax):
    return tuple(
        Decimal(row[field]) if field in row else None
        for field in (f"abo_{tax}", f"energy_{tax}", f"hc_{tax}")
    )


def complete_prices(row, tax):
    if row is None or row["option"] == "HSC":
        return False
    fields = [f"abo_{tax}", f"energy_{tax}"]
    if row["option"] == "HP/HC":
        fields.append(f"hc_{tax}")
    return all(field in row for field in fields)


def annual_costs(volume, components):
    fixed = sum(map(decimal_value, components["fixed"].values()), Decimal(0))
    variable = sum(map(decimal_value, components["variable"].values()), Decimal(0))
    return fixed, variable, fixed + variable * decimal_value(volume)


def sold_annual_parts(row, volume, share, components, policy=None):
    from ttc import SOLD_HTT

    volume = decimal_value(volume)
    abo, variable_revenue, _ = annual_bill(
        volume, share, row["abo_htt"], row["energy_htt"], row.get("hc_htt")
    )
    if policy and policy.get("basis") != SOLD_HTT:
        if "network" in policy["rules"]["fixed"]["included"]:
            abo += decimal_value(components["fixed"].get("fixed_network", 0))
        if "network" in policy["rules"]["energy"]["included"]:
            variable_revenue += (
                decimal_value(components["variable"].get("network", 0)) * volume
            )
    return abo, variable_revenue


GROSS_MARGIN_HELP = (
    "CA annuel HTT = abonnement vendu HTT + prix variable vendu HTT × consommation. "
    "Pour une offre indexée, le prix variable vendu correspond au prix de référence HT × (1 + écart cible). "
    "Marge brute annuelle par PDL = CA HTT − fourniture directe (sourcing, CEE, GO et RE/capacité en électricité "
    "ou CE/CPB en gaz) − réseau fixe et variable. Taux = marge brute ÷ CA HTT × 100."
)


def gross_pdl(row, volume, share, components, policy=None):
    volume = decimal_value(volume)
    abo, energy = sold_annual_parts(row, volume, share, components, policy)
    gas = row["option"] in ("T1", "T2")
    supply_fields = (
        ("sourcing", "cee", "origin", "ce", "cpb")
        if gas
        else ("sourcing", "cee", "origin", "re", "capacity")
    )
    variable = components["variable"]
    required = (*supply_fields, "network")
    missing = [key for key in required if variable.get(key) in (None, "")]
    if components["fixed"].get("fixed_network") in (None, ""):
        missing.append("réseau fixe")
    if missing:
        labels = {
            "origin": "GO",
            "capacity": "capacité",
            "network": "réseau variable",
            "cee": "CEE",
            "re": "RE",
            "ce": "CE",
            "cpb": "CPB",
        }
        raise ValueError(
            "Coûts directs manquants · "
            + ", ".join(labels.get(key, key) for key in missing)
        )
    supply = sum(decimal_value(variable.get(key, 0)) for key in supply_fields) * volume
    network = (
        decimal_value(components["fixed"].get("fixed_network", 0))
        + decimal_value(variable.get("network", 0)) * volume
    )
    revenue = abo + energy
    result = revenue - supply - network
    return {
        "revenue": revenue,
        "supply": supply,
        "network": network,
        "margin": result,
        "rate": result / revenue * 100 if revenue else None,
    }


def annual_economics(row, volume, share, components, policy=None, formulas=None):
    volume = decimal_value(volume)
    abo, variable_revenue = sold_annual_parts(row, volume, share, components, policy)
    fixed, variable, cost = annual_costs(volume, components)
    revenue = abo + variable_revenue
    expressions = (policy or {}).get("formulas") or formulas
    fixed_margin, margin = (
        gross_margin(expressions, abo, variable_revenue, fixed, variable, volume)
        if expressions
        else (abo - fixed, revenue - cost)
    )
    return {
        "fixed": fixed,
        "variable": variable,
        "cost": cost,
        "floor": (cost - abo) / volume if volume else None,
        "revenue": revenue,
        "margin": margin,
        "fixed_margin": fixed_margin,
    }
