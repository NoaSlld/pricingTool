"""Validation et lecture des grilles de référence, anciennes et nouvelles."""

from decimal import Decimal

import pandas as pd

from domain import DIMENSIONS, PRICE_LABELS, decimal_value, price, price_fields

PRVG_LABELS = {
    "abo_ht": "Abonnement HT (€/an)",
    "abo_ttc": "Abonnement TTC (€/an)",
    "avg_ht": "Moyenne HT (€/kWh)",
    "avg_ttc": "Moyenne TTC (€/kWh)",
    "min_ht": "Basse HT (€/kWh)",
    "min_ttc": "Basse TTC (€/kWh)",
    "max_ht": "Haute HT (€/kWh)",
    "max_ttc": "Haute TTC (€/kWh)",
}


def reference_grid(kind):
    if kind == "TRVe":
        return {
            option: (
                DIMENSIONS[option],
                {
                    key: PRICE_LABELS[key].replace(
                        "Énergie / HP",
                        "Énergie Base" if option == "Base" else "Heures pleines",
                    )
                    for key in price_fields(option)
                },
            )
            for option in ("Base", "HP/HC")
        }
    return {"PRVG": (("T1", "T2"), PRVG_LABELS)}


def parse_rate_rows(kind, tables):
    rows = []
    for option, records in tables.items():
        for original in records:
            dimension = original["dimension"]
            fields = {
                key: str(value).strip() if not pd.isna(value) else ""
                for key, value in original.items()
                if key != "dimension"
            }
            if kind == "TRVe" and not any(fields.values()):
                continue
            required = () if kind == "TRVe" else ("abo_ttc", "avg_ttc")
            label = f"{option} · {dimension} kVA" if kind == "TRVe" else dimension
            if any(not fields.get(key) for key in required):
                raise ValueError(
                    f"{label} · renseignez tous les tarifs obligatoires de la ligne."
                )
            try:
                rates = {key: price(value) for key, value in fields.items() if value}
                if kind == "TRVe":
                    for key, value in rates.items():
                        number = Decimal(value).quantize(Decimal("0.00001"))
                        if number != decimal_value(fields[key]):
                            raise ValueError("Saisissez au maximum cinq décimales.")
                        rates[key] = format(number, "f")
            except ValueError as exc:
                raise ValueError(f"{label} · {exc}") from exc
            if kind == "PRVG":
                for suffix in ("ht", "ttc"):
                    if f"avg_{suffix}" not in rates:
                        continue
                    mean = decimal_value(rates[f"avg_{suffix}"])
                    low, high = rates.get(f"min_{suffix}"), rates.get(f"max_{suffix}")
                    if (low is not None and decimal_value(low) > mean) or (
                        high is not None and decimal_value(high) < mean
                    ):
                        raise ValueError(
                            f"{label} · la moyenne doit être comprise dans la fourchette saisie."
                        )
                rows.append({"option": dimension, **rates})
            else:
                rows.append({"option": option, "dimension": dimension, **rates})
    if not rows:
        raise ValueError("Renseignez au moins une ligne tarifaire.")
    if kind == "PRVG" and {row["option"] for row in rows} != {"T1", "T2"}:
        raise ValueError("Renseignez les tarifs moyens T1 et T2.")
    return rows


def rate_rows(reference):
    if "rows" in reference:
        return reference["rows"]
    row = {
        "option": reference["option"],
        "dimension": reference.get("dimension", ""),
        "abo_ttc": reference["subscription"],
    }
    if reference["kind"] == "PRVG":
        row["avg_ttc"] = reference["hp"]
    else:
        row["energy_ttc"] = reference["hp"]
        if reference.get("hc"):
            row["hc_ttc"] = reference["hc"]
    return [row]


def benchmarks(reference):
    gas = reference["kind"] == "PRVG"
    return [
        {
            "kind": reference["kind"],
            "date": reference["date"],
            "name": reference["name"],
            "option": row["option"],
            "dimension": row.get("dimension", ""),
            "subscription": row["abo_ttc"],
            "hp": row["avg_ttc" if gas else "energy_ttc"],
            "hc": row.get("hc_ttc"),
        }
        for row in rate_rows(reference)
        if "abo_ttc" in row
        and ("avg_ttc" if gas else "energy_ttc") in row
        and (gas or row["option"] != "HP/HC" or "hc_ttc" in row)
    ]
