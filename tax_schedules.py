"""Sources et calculs des taxes datées du registre."""

from domain import decimal_value

FTAS = ("CU0", "CU4", "MU2", "MU4")
CTA_FIELDS = {
    "CTA électricité": {"rate": "Taux CTA (%)"},
    "CTA gaz": {
        "distribution": "Taux de distribution (%)",
        "transport": "Taux de transport (%)",
        "coefficient": "Coefficient de proportionnalité",
        "T1": "Abonnement annuel avec RF T1 (€/an)",
        "T2": "Abonnement annuel avec RF T2 (€/an)",
    },
}
VAT_FIELDS = {"vat_fixed": "TVA abonnement (%)", "vat_energy": "TVA énergie (%)"}
TURPE_CTA = {
    "management": "Gestion BT · contrat unique (€/an)",
    "metering": "Comptage BT (€/an)",
    **{fta: f"Soutirage {fta} · coefficient de puissance (€/kVA/an)" for fta in FTAS},
}


def calculated_cta(snapshot, option, dimension, fta):
    gas = option in ("T1", "T2")
    schedule = snapshot.get("CTA gaz" if gas else "CTA électricité")
    if not schedule:
        return None
    data = schedule["values"]
    if gas:
        return (
            decimal_value(data[option])
            * (
                decimal_value(data["distribution"])
                + decimal_value(data["transport"]) * decimal_value(data["coefficient"])
            )
            / 100
        )
    source = snapshot.get("TURPE", {}).get("cta_sources", {})
    if not all(key in source for key in ("management", "metering", fta)):
        raise ValueError(
            f"Sources CTA manquantes dans le TURPE · {fta} · {dimension} kVA."
        )
    return (
        decimal_value(data["rate"])
        / 100
        * (
            decimal_value(source["management"])
            + decimal_value(source["metering"])
            + decimal_value(source[fta]) * decimal_value(dimension)
        )
    )
