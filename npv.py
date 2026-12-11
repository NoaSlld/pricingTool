"""Construction tarifaire et valeur client selon les hypothèses saisies."""

from domain import decimal_value


def offer_costs(
    volume,
    reference_fixed,
    reference_variable,
    network_fixed,
    network_variable,
    fixed,
    variable,
    uplift,
):
    (
        volume,
        reference_fixed,
        reference_variable,
        network_fixed,
        network_variable,
        uplift,
    ) = map(
        decimal_value,
        (
            volume,
            reference_fixed,
            reference_variable,
            network_fixed,
            network_variable,
            uplift,
        ),
    )
    if volume <= 0:
        raise ValueError(
            "Consommation annuelle (MWh) · Saisissez une valeur supérieure à zéro."
        )
    if reference_variable <= 0:
        raise ValueError(
            "Référence variable HT (€/MWh) · Saisissez une valeur supérieure à zéro."
        )
    gross_unit = sum(map(decimal_value, variable.values()))
    fixed_total = sum(map(decimal_value, fixed.values())) + network_fixed
    variable_unit = gross_unit + network_variable
    subscription = reference_fixed + uplift * 12
    total_cost = fixed_total + variable_unit * volume
    return {
        "Consommation annuelle (MWh)": volume,
        "Référence fixe HT (€/an)": reference_fixed,
        "Référence variable HT (€/MWh)": reference_variable,
        "Référence variable HT (€/an)": reference_variable * volume,
        "Référence totale HT (€/an)": reference_fixed + reference_variable * volume,
        "Réseau fixe (€/an)": network_fixed,
        "Réseau variable (€/MWh)": network_variable,
        "Réseau variable (€/an)": network_variable * volume,
        "Réseau total (€/an)": network_fixed + network_variable * volume,
        "Gross costs (€/MWh)": gross_unit,
        "Gross costs (€/an)": gross_unit * volume,
        "Coût variable (€/MWh)": variable_unit,
        "Coût variable (€/an)": variable_unit * volume,
        "Coût fixe (€/an)": fixed_total,
        "Coût total HTT (€/an)": total_cost,
        "Coût total HTT (€/MWh)": total_cost / volume,
        "Coût total vs référence (%)": (
            total_cost / (reference_fixed + reference_variable * volume) - 1
        )
        * 100,
        "Abonnement vendu HTT (€/an)": subscription,
        "Écart abonnement vs référence (€/an)": subscription - reference_fixed,
        "Indicateur fixe demandé (HTT − référence − 1)": subscription
        - reference_fixed
        - 1,
    }


def channel_result(costs, channel):
    volume = costs["Consommation annuelle (MWh)"]
    reference = costs["Référence variable HT (€/MWh)"]
    subscription = costs["Abonnement vendu HTT (€/an)"]
    cost = costs["Coût total HTT (€/an)"]
    cac, target, year1, year2, year3, churn, lever, weight = (
        decimal_value(channel[key])
        for key in ("cac", "target", "r1", "r2", "r3", "churn", "lever", "weight")
    )
    for label, valid in (
        ("CAC €/PDL", cac >= 0),
        ("Poids", weight >= 0),
        ("Cible vs réf. %", target >= -100),
        ("Levier marge %", lever >= -100),
        ("Churn LT % (strictement positif, maximum 100 %)", 0 < churn <= 100),
        ("Rét. A1 % (0 à 100 %)", 0 <= year1 <= 100),
        ("Rét. A2 % (0 à 100 %)", 0 <= year2 <= 100),
        ("Rét. A3 % (0 à 100 %)", 0 <= year3 <= 100),
    ):
        if not valid:
            raise ValueError(f"{label} · Valeur hors limites.")
    r1 = year1 / 100
    r2 = r1 * year2 / 100
    r3 = r2 * year3 / 100
    churn /= 100
    survival = (
        (1 + r1) / 2
        + (r1 + r2) / 2
        + (r2 + r3) / 2
        + (1 + lever / 100) * r3 * (1 - churn / 2) / churn
    )
    sold = reference * (1 + target / 100)
    margin = subscription + sold * volume - cost
    floor = (cost - subscription) / volume
    return {
        "Canal": channel["name"],
        "Poids": weight,
        "CAC (€/PDL)": cac,
        "Prix plancher (€/MWh)": floor,
        "Prix plancher avec CAC (€/MWh)": floor + cac / volume,
        "Plancher vs référence (%)": (floor / reference - 1) * 100,
        "Prix vendu HTT (€/MWh)": sold,
        "Marge nette (€/an)": margin,
        "Marge année 1 avec CAC (€)": margin - cac,
        "Rétention cumulée fin A1 (%)": r1 * 100,
        "Rétention cumulée fin A2 (%)": r2 * 100,
        "Rétention cumulée fin A3 (%)": r3 * 100,
        "Survie cumulée": survival,
        "NPV (€/PDL)": margin * survival - cac,
    }
