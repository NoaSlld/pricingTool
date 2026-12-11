"""Modèles de vue du portefeuille et de l’historique."""

from decimal import Decimal

from advanced import FIXED, TAXES, VARIABLE
from domain import (
    PRICE_LABELS,
    STATUSES,
    family,
    offer_modes,
    price_fields,
    tariff_rows,
)
from pricing import margin_value
from ttc import AMOUNTS, RULES
from views import grid_name

GRID_FIELDS = {
    "mode": "Indexation",
    "index_gap": "Écart à l’indice",
    "note": "Note",
    "name": "Nom de la grille",
    "haugazel_id": "ID Haugazel",
    "status": "Statut",
    "start": "Début de commercialisation",
    "end": "Fin de commercialisation",
}


def offer_summary(records, include_expired=False):
    portfolio = []
    for item in records:
        offer = item["data"]
        active = [grid for grid in offer["grids"] if grid["status"] in STATUSES[:2]]
        margins = {}
        for kind, label in (("planned", "théorique"), ("actual", "réalisée")):
            for grid in offer["grids"] if include_expired else active:
                value = margin_value(grid, kind)
                if value is not None:
                    period = grid["margin"]["period"]
                    key = (period, label)
                    margins[key] = margins.get(key, Decimal(0)) + value
        portfolio.append(
            {
                "Offre": offer["name"],
                "Identifiant": offer["code"],
                "Fluide": offer["fluid"],
                "Clientèle": offer["client"],
                "Tarification": offer_modes(offer),
                "Grilles actives": len(active),
                "En commercialisation": sum(
                    grid["status"] == STATUSES[0] for grid in active
                ),
                "Grilles total": len(offer["grids"]),
                "_margins": margins,
            }
        )
    return portfolio


def grid_snapshots(events):
    """Une version uniquement lorsque le contenu de la grille change."""
    by_grid = {}
    for event in sorted(events, key=lambda part: part["revision"]):
        offer = event["data"]
        for grid in offer["grids"]:
            versions = by_grid.setdefault(grid["id"], [])
            if not versions or versions[-1]["grid"] != grid:
                versions.append({"event": event, "offer": offer, "grid": grid})
    return by_grid


def snapshot_values(snapshot):
    if snapshot is None:
        return {}
    grid = snapshot["grid"]
    values = {("", label): grid.get(key) for key, label in GRID_FIELDS.items()}
    values[("", "Grille précédente")] = grid_name(
        snapshot["offer"], grid.get("previous")
    )
    margin = grid.get("margin", {})
    if margin:
        values[("", "Période des marges")] = margin["period"]
    for kind, label in (("planned", "théorique"), ("actual", "réalisée")):
        for field, description in (("revenue", "Revenu"), ("cost", "Coût")):
            if amount := margin.get(f"{kind}_{field}"):
                values[("", f"{description} · {label} (€ HT)")] = Decimal(amount)
    policy = grid.get("ttc_policy")
    values[("", "Mode TTC")] = "Calcul automatique" if policy else "Saisie manuelle"
    if policy:
        for field, value in policy["values"].items():
            values[("", AMOUNTS[field])] = Decimal(value)
        for group, rules in policy["rules"].items():
            label = "Abonnement" if group == "fixed" else "Énergie"
            for kind, name in (
                ("included", "Composantes TTC"),
                ("taxable", "Assiette TVA"),
            ):
                values[("", f"{name} · {label}")] = ", ".join(
                    RULES[group][field] for field in rules[kind]
                )
        for group, formulas in policy.get("formulas", {}).items():
            for stage, expression in formulas.items():
                values[
                    (
                        "",
                        f"Formule {stage.upper()} · {'Abonnement' if group == 'fixed' else 'Énergie'}",
                    )
                ] = expression
    for dimension, components in grid.get("components", {}).items():
        for group, fields in components.items():
            for field, amount in fields.items():
                labels = (
                    FIXED
                    if group == "fixed"
                    else TAXES
                    if group == "taxes"
                    else VARIABLE.get(family(snapshot["offer"]["fluid"]), {})
                )
                values[(dimension, labels.get(field, field))] = Decimal(amount)
    for row in tariff_rows(grid):
        for field in price_fields(row["option"]):
            if field not in row:
                continue
            values[(f"{row['option']} · {row['dimension']}", PRICE_LABELS[field])] = (
                Decimal(row[field])
            )
    return {key: value for key, value in values.items() if value not in (None, "")}


def compare_grids(before, after):
    old, new = snapshot_values(before), snapshot_values(after)
    output = []
    for dimension, field in dict.fromkeys([*old, *new]):
        key = (dimension, field)
        left, right = old.get(key), new.get(key)
        if left == right:
            continue
        delta = (
            str(right - left)
            if isinstance(right, Decimal) and isinstance(left, Decimal)
            else ""
        )
        output.append(
            {
                "Type": "Ajouté"
                if left is None
                else "Retiré"
                if right is None
                else "Modifié",
                "Option · Puissance / Zone": dimension,
                "Champ": field,
                "Avant": "" if left is None else str(left),
                "Après": "" if right is None else str(right),
                "Écart": delta,
            }
        )
    return output


def predecessor_snapshots(snapshots, grid_id):
    """Suit les liens vers les grilles précédentes à leur date de remplacement."""
    chain = []
    seen = {grid_id}
    successor = snapshots[grid_id]
    cutoff = successor[0]["event"]["revision"]
    previous = successor[-1]["grid"]["previous"]
    while previous and previous not in seen:
        seen.add(previous)
        versions = [
            part
            for part in snapshots.get(previous, ())
            if part["event"]["revision"] <= cutoff
        ]
        if not versions:
            break
        chain.append(versions)
        cutoff = versions[0]["event"]["revision"]
        previous = versions[-1]["grid"]["previous"]
    return [part for versions in reversed(chain) for part in versions]
