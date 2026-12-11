"""Calculs métier de simulation et règles de cohérence."""

import itertools
from decimal import Decimal

from domain import decimal_value, family, tariff_rows
from formulas import gross_margin
from pricing import annual_bill, annual_costs
from ttc import billing_parts, energy_quantities, formula_bill, policy_taxes

FIXED = {
    "management": "Coût de gestion",
    "supplier": "Rémunération fournisseur",
    "bad_debt": "Bad debt",
    "investment": "Investissement bad debt",
    "fixed_network": "Réseau fixe",
    "irrecoverable": "Irrécouvrables",
}
PRESETS = {
    "management": "42.00",
    "supplier": "7.80",
    "bad_debt": "42.00",
    "investment": "-20.00",
}
VARIABLE = {
    "Électricité": {
        "cee": "CEE",
        "re": "Responsabilité d’équilibre (RE)",
        "capacity": "Garantie de capacité",
        "origin": "Garanties d’origine",
        "sourcing": "Sourcing",
        "network": "TURPE variable",
    },
    "Gaz": {
        "sourcing": "Sourcing",
        "cee": "CEE",
        "ce": "CE",
        "cpb": "CPB",
        "origin": "Garanties d’origine (GO)",
        "network": "ATRT / ATRD variable",
    },
}
TAXES = {
    "fixed_tax": "Taxes fixes (€/an)",
    "unit_tax": "Taxes variables (€/MWh)",
    "vat_fixed": "TVA abonnement (%)",
    "vat_energy": "TVA consommation (%)",
}


def counts(row, volume, share):
    subscription, variable, _ = annual_bill(
        volume, share, row["abo_htt"], row["energy_htt"], row.get("hc_htt")
    )
    return subscription, variable


def invoice_at_custom_ttc(row, volume, share, components, policy, taxes, pass_through):
    baseline = policy_taxes(policy, row)
    updated = baseline if taxes is None else taxes
    fraction = decimal_value(pass_through) / 100
    amounts = []
    for field, quantity in [
        ("abo_ttc", Decimal(1)),
        *energy_quantities(row, volume, share),
    ]:
        htt, _, old = formula_bill(row, policy, field, baseline)
        _, _, new = formula_bill(row, policy, field, updated)
        charged = old + fraction * (new - old)
        if charged != new:
            # Resolves the new pre-tax selling price consistent with the absorbed change.
            for _ in range(24):
                _, _, actual = formula_bill(row, policy, field, updated, htt)
                if abs(actual - charged) < Decimal("0.0000000001"):
                    break
                step = Decimal(".0001")
                _, _, shifted = formula_bill(row, policy, field, updated, htt + step)
                slope = (shifted - actual) / step
                if slope <= 0:
                    raise ValueError(
                        "La formule TTC doit croître avec le HTT pour simuler l’absorption."
                    )
                htt += (charged - actual) / slope
            else:
                raise ValueError(
                    "Le HTT correspondant à ce TTC n’a pas pu être déterminé."
                )
        amounts.append((charged * quantity, htt * quantity))
    fixed, variable, _ = annual_costs(volume, components)
    _, margin = gross_margin(
        policy["formulas"],
        amounts[0][1],
        sum(amount[1] for amount in amounts[1:]),
        fixed,
        variable,
        volume,
    )
    return sum(amount[0] for amount in amounts), margin


def estimate(row, volume, share, components, taxes=None, pass_through=100, policy=None):
    """Répartition de la variation TTC entre client et fournisseur à assiette explicite."""
    volume = decimal_value(volume)
    if policy and policy.get("formulas"):
        return invoice_at_custom_ttc(
            row, volume, share, components, policy, taxes, pass_through
        )
    fixed, energy = counts(row, volume, share)

    def automatic_invoice(tax):
        fixed_parts = billing_parts(row, policy, "abo_ttc", tax)
        sub_total, sub_exempt, sub_rate, sub_levy = fixed_parts
        energy_total = energy_exempt = energy_levy = Decimal(0)
        for field, consumption in energy_quantities(row, volume, share):
            total, exempt, _, levy = billing_parts(row, policy, field, tax)
            energy_total += total * consumption
            energy_exempt += exempt * consumption
            energy_levy += levy * consumption
        energy_rate = decimal_value(tax["vat_energy"]) / 100
        return (
            (sub_total, energy_total),
            (sub_levy, energy_levy),
            (1 + sub_rate, 1 + energy_rate),
            (sub_exempt, energy_exempt),
        )

    def invoice(tax):
        if policy is not None:
            return automatic_invoice(tax)
        fixed_levy = decimal_value(tax["fixed_tax"])
        unit_levy = decimal_value(tax["unit_tax"]) * volume
        vf = 1 + decimal_value(tax["vat_fixed"]) / 100
        ve = 1 + decimal_value(tax["vat_energy"]) / 100
        return (
            ((fixed + fixed_levy) * vf, (energy + unit_levy) * ve),
            (fixed_levy, unit_levy),
            (vf, ve),
            (Decimal(0), Decimal(0)),
        )

    baseline = policy_taxes(policy, row) if policy is not None else components["taxes"]
    current, _, _, _ = invoice(baseline)
    updated, levies, rates, exempt = invoice(taxes if taxes is not None else baseline)
    share_pass = decimal_value(pass_through) / 100
    charged = tuple(
        old + share_pass * (new - old) for old, new in zip(current, updated)
    )
    revenue = sum(
        (amount - untaxed) / rate + untaxed - levy
        for amount, rate, levy, untaxed in zip(charged, rates, levies, exempt)
    )
    _, _, cost = annual_costs(volume, components)
    return sum(charged), revenue - cost


def coherence(offer):
    issues = []
    for grid in offer["grids"]:
        for option in dict.fromkeys(row["option"] for row in tariff_rows(grid)):
            rows = [row for row in tariff_rows(grid) if row["option"] == option]
            gas = family(offer["fluid"]) == "Gaz"

            def rank(row, gas=gas):
                value = row["dimension"].removeprefix("Z") if gas else row["dimension"]
                return int(value) if value.isdecimal() else None

            ordered = sorted((row for row in rows if rank(row) is not None), key=rank)
            fields = (
                ("energy_htt", "energy_ttc", "abo_htt", "abo_ttc")
                if gas
                else ("abo_htt", "abo_ttc")
            )
            for left, right in itertools.pairwise(ordered):
                for field in fields:
                    if (
                        field in right
                        and field in left
                        and Decimal(right[field]) < Decimal(left[field])
                    ):
                        issues.append(
                            (
                                grid["name"],
                                option,
                                left["dimension"],
                                right["dimension"],
                                field,
                            )
                        )
    return issues


def reverse_prices(
    monthly, volume, share, margin, mode, subscription, hp, hc=None, allocation=20
):
    """Déduit une réserve annuelle, puis répartit le budget tarifaire disponible."""
    budget = decimal_value(monthly) * 12 - decimal_value(margin)
    kwh = decimal_value(volume) * 1000
    hc_kwh = kwh * decimal_value(share) / 100 if hc is not None else Decimal(0)
    hp_kwh = kwh - hc_kwh
    hc_cost = hc_kwh * decimal_value(hc or 0)
    if mode == "unit":
        fixed = budget - hc_cost - hp_kwh * decimal_value(hp)
        unit = decimal_value(hp)
    else:
        fixed = (
            decimal_value(subscription)
            if mode == "fixed"
            else (budget - hc_cost) * decimal_value(allocation) / 100
            if hp_kwh
            else budget - hc_cost
        )
        remaining = budget - fixed - hc_cost
        unit = remaining / hp_kwh if hp_kwh else None
        if remaining < 0:
            raise ValueError(
                "L’abonnement et les heures creuses dépassent le budget disponible."
            )
    if fixed < 0:
        raise ValueError("Les montants retenus dépassent le budget disponible.")
    return fixed, unit


def distributed_churn(
    clients,
    volume,
    margin,
    subscription,
    unit,
    churn,
    fixed_mode,
    fixed_change,
    energy_mode,
    energy_change,
    months,
    new_variable_cost,
):
    if not 0 <= months <= 12:
        raise ValueError("La répartition doit être comprise entre 0 et 12 mois.")
    (
        clients,
        volume,
        margin,
        subscription,
        unit,
        churn,
        fixed_change,
        energy_change,
        new_variable_cost,
    ) = map(
        decimal_value,
        (
            clients,
            volume,
            margin,
            subscription,
            unit,
            churn,
            fixed_change,
            energy_change,
            new_variable_cost,
        ),
    )
    fixed_delta = (
        subscription * fixed_change / 100 if fixed_mode == "%" else fixed_change
    )
    unit_delta = unit * energy_change / 100 if energy_mode == "%" else energy_change
    if subscription + fixed_delta < 0 or unit + unit_delta < 0:
        raise ValueError("Les tarifs simulés doivent être positifs ou nuls.")
    lost = clients * churn / 100
    retained = clients - lost
    # Uniform departures over the first N months mean N/2 months of exposure among those lost.
    annual_clients = retained + lost * Decimal(months) / 24
    baseline = clients * volume * margin
    churn_effect = (annual_clients - clients) * volume * margin
    price_effect = annual_clients * (fixed_delta + unit_delta * volume * 1000)
    cost_effect = -annual_clients * volume * new_variable_cost
    return {
        "baseline": baseline,
        "projected": baseline + churn_effect + price_effect + cost_effect,
        "retained": retained,
        "subscription": subscription + fixed_delta,
        "unit": unit + unit_delta,
        "churn_effect": churn_effect,
        "price_effect": price_effect,
        "cost_effect": cost_effect,
    }


def price_churn_result(
    clients,
    volume,
    margin,
    subscription,
    unit,
    churn,
    component,
    mode,
    change,
    departure_month=1,
    fixed_costs=0,
    new_variable_cost=0,
):
    """Pont de résultat annuel avec churn ponctuel et nouveaux tarifs au mois 1."""
    (
        clients,
        volume,
        margin,
        subscription,
        unit,
        churn,
        change,
        fixed_costs,
        new_variable_cost,
    ) = map(
        decimal_value,
        (
            clients,
            volume,
            margin,
            subscription,
            unit,
            churn,
            change,
            fixed_costs,
            new_variable_cost,
        ),
    )
    original = subscription if component == "Abonnement" else unit
    delta = original * change / 100 if mode == "%" else change
    fixed_delta = delta if component == "Abonnement" else Decimal(0)
    unit_delta = delta if component == "Énergie" else Decimal(0)
    if original + delta < 0:
        raise ValueError("Le nouveau tarif serait négatif.")
    retained = clients * (1 - churn / 100)
    annual_clients = retained + (clients - retained) * Decimal(departure_month - 1) / 12
    baseline_contribution = clients * volume * margin
    churn_effect = (annual_clients - clients) * volume * margin
    price_effect = annual_clients * (fixed_delta + unit_delta * volume * 1000)
    cost_effect = -annual_clients * volume * new_variable_cost
    baseline = baseline_contribution - fixed_costs
    return {
        "baseline": baseline,
        "projected": baseline + churn_effect + price_effect + cost_effect,
        "retained": retained,
        "subscription": subscription + fixed_delta,
        "unit": unit + unit_delta,
        "churn_effect": churn_effect,
        "price_effect": price_effect,
        "cost_effect": cost_effect,
        "annual_clients": annual_clients,
    }
