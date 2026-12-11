"""Règles tarifaires indépendantes de Streamlit et PostgreSQL."""

from contextvars import ContextVar
from copy import deepcopy
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

FLUIDS = ("Électricité", "Gaz")
CLIENTS = ("Résidentiel", "Professionnel")
MODES = ("Indexée", "Fixe")
STATUSES = ("Commercialisée", "Portefeuille", "Éteinte", "Brouillon")
LEGACY_STATUSES = dict(
    zip(("En commercialisation", "En application", "Échue"), STATUSES)
)
OPTIONS = {"Électricité": ("Base", "HP/HC", "HSC"), "Gaz": ("T1", "T2")}
DIMENSIONS = {
    "Base": tuple(str(n) for n in (3, 6, 9, 12, 15, 18, 24, 30, 36)),
    "T1": ("Z1", "Z2", "Z3"),
    "T2": tuple(f"Z{n}" for n in range(1, 7)),
}
DIMENSIONS["HP/HC"] = DIMENSIONS["Base"]
DIMENSIONS["HSC"] = DIMENSIONS["Base"]
DEFAULT_CATALOGUE = {
    fluid: {
        "family": fluid,
        "options": {option: list(DIMENSIONS[option]) for option in OPTIONS[fluid]},
    }
    for fluid in FLUIDS
}
SESSION_CATALOGUE = ContextVar("pricing_catalogue", default=DEFAULT_CATALOGUE)


def configure_catalogue(data):
    data = deepcopy(data)
    for fluid in data.values():
        if fluid["family"] == "Électricité" and "HSC" not in fluid["options"]:
            fluid["options"]["HSC"] = list(DIMENSIONS["HSC"])
    SESSION_CATALOGUE.set(data)


def catalogue_data():
    return SESSION_CATALOGUE.get()


def fluids():
    return tuple(catalogue_data())


def family(fluid):
    return catalogue_data().get(fluid, {}).get("family", fluid)


def fluid_options(fluid):
    return tuple(catalogue_data().get(fluid, {}).get("options", {}))


def option_dimensions(fluid, option):
    return tuple(catalogue_data().get(fluid, {}).get("options", {}).get(option, ()))


PRICE_LABELS = {
    "abo_htt": "Abonnement HTT (€/an)",
    "abo_ttc": "Abonnement TTC (€/an)",
    "energy_htt": "Énergie / HP HTT (€/kWh)",
    "energy_ttc": "Énergie / HP TTC (€/kWh)",
    "hc_htt": "Heures creuses HTT (€/kWh)",
    "hc_ttc": "Heures creuses TTC (€/kWh)",
}

HSC_PERIODS = {
    f"{period}_{season}": f"{label} {season_label}"
    for season, season_label in (("summer", "été"), ("winter", "hiver"))
    for period, label in (
        ("hp", "Heures pleines"),
        ("hc", "Heures creuses"),
        ("hsc", "Heures super-creuses"),
    )
}
PRICE_LABELS.update(
    {
        f"{key}_{tax.lower()}": f"{label} {tax} (€/kWh)"
        for key, label in HSC_PERIODS.items()
        for tax in ("HTT", "TTC")
    }
)


def paris_today():
    return datetime.now(ZoneInfo("Europe/Paris")).date()


def identifier():
    return str(uuid4())


def decimal_value(value):
    try:
        result = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Saisissez un nombre décimal valide.") from exc
    if not result.is_finite():
        raise ValueError("Saisissez un nombre décimal fini.")
    return result


def price(value):
    result = decimal_value(value)
    if not 0 <= result <= 1_000_000:
        raise ValueError("Un tarif doit être compris entre 0 et 1 000 000.")
    return format(result.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f")


def grid_mode(offer, grid):
    return grid.get("mode", offer.get("mode", MODES[0]))


def offer_modes(offer):
    return (
        " / ".join(dict.fromkeys(grid_mode(offer, grid) for grid in offer["grids"]))
        or "—"
    )


def normalize_offer(offer, today=None):
    day = (today or paris_today()).isoformat()
    for grid in offer["grids"]:
        grid["status"] = LEGACY_STATUSES.get(grid["status"], grid["status"])
        grid.setdefault("mode", offer.get("mode", MODES[0]))
    by_id = {grid["id"]: grid for grid in offer["grids"]}
    for grid in offer["grids"]:
        next_grid = by_id.get(grid.get("replacement"))
        if (
            grid["status"] == STATUSES[0]
            and next_grid
            and next_grid.get("commercial_switch", False)
            and next_grid["start"] <= day
        ):
            grid["status"] = STATUSES[1]
    return offer


def validate(offer):
    if any(not offer[field].strip() for field in ("code", "name", "supplier", "grd")):
        raise ValueError("Renseignez l’identifiant, le nom, le fournisseur et le GRD.")
    if offer["fluid"] not in fluids() or offer["client"] not in CLIENTS:
        raise ValueError("Le fluide, la clientèle ou le mode tarifaire est invalide.")
    if not 1 <= offer["months"] <= 600:
        raise ValueError("La durée doit être comprise entre 1 et 600 mois.")

    grids = offer["grids"]
    by_id = {grid["id"]: grid for grid in grids}
    if len(by_id) != len(grids):
        raise ValueError("Chaque grille doit avoir un identifiant distinct.")

    for grid in grids:
        if not grid["name"].strip():
            raise ValueError("Renseignez le nom de la grille.")
        if grid_mode(offer, grid) not in MODES:
            raise ValueError("Indexation de grille invalide.")
        if grid["status"] not in (*STATUSES, *LEGACY_STATUSES):
            raise ValueError("Le statut de la grille est invalide.")
        if not grid["start"]:
            raise ValueError("Renseignez la date de début de commercialisation.")
        start = date.fromisoformat(grid["start"])
        if grid["end"] and date.fromisoformat(grid["end"]) < start:
            raise ValueError("La date de fin précède la date de début.")
        rows = tariff_rows(grid)
        dimensions = {(row["option"], row["dimension"]) for row in rows}
        if (not rows and grid["status"] != STATUSES[3]) or len(dimensions) != len(rows):
            raise ValueError(
                "Saisissez une seule ligne par option et puissance ou zone."
            )
        required = (
            {tuple(pair) for pair in grid["catalogue"]}
            if "catalogue" in grid
            else {
                (option, dimension)
                for option, values in DEFAULT_CATALOGUE.get(
                    offer["fluid"], {"options": {}}
                )["options"].items()
                for dimension in values
            }
        )
        if not dimensions <= required:
            raise ValueError("Option, puissance ou zone incompatible avec le fluide.")
        for row in rows:
            present = [field for field in price_fields(row["option"]) if field in row]
            if not present:
                raise ValueError("Renseignez au moins un tarif par ligne enregistrée.")
            for field in present:
                price(row[field])
        for link in ("previous", "position"):
            target = by_id.get(grid[link])
            if grid[link] and (target is None or target["id"] == grid["id"]):
                raise ValueError("Sélectionnez une autre grille de la même offre.")
        visited = {grid["id"]}
        previous = grid["previous"]
        while previous:
            if previous in visited:
                raise ValueError("Le lien vers la grille précédente forme une boucle.")
            visited.add(previous)
            if previous not in by_id:
                raise ValueError("La grille précédente est introuvable.")
            previous = by_id[previous]["previous"]


def tariff_rows(grid):
    """Lit également les anciennes grilles mono-option et leurs instantanés."""
    if "option" in grid:
        return [dict(row, option=grid["option"]) for row in grid["rows"]]
    return grid["rows"]


def grid_dimensions(fluid):
    return [
        (option, dimension)
        for option in fluid_options(fluid)
        for dimension in option_dimensions(fluid, option)
    ]


def tariff_row(grid, option, dimension):
    return next(
        (
            row
            for row in tariff_rows(grid)
            if (row["option"], row["dimension"]) == (option, dimension)
        ),
        None,
    )


def sorted_grids(grids):
    return sorted(
        grids,
        key=lambda grid: (
            STATUSES.index(LEGACY_STATUSES.get(grid["status"], grid["status"])),
            -date.fromisoformat(grid["start"]).toordinal(),
            grid["name"].casefold(),
        ),
    )


def active_grids(offer, day):
    return [
        grid
        for grid in sorted_grids(offer["grids"])
        if grid["status"] in STATUSES[:2]
        and grid["start"] <= day
        and (grid["status"] == STATUSES[1] or not grid["end"] or grid["end"] >= day)
    ]


def offer_status(offer):
    lead = next(
        iter(
            active_grids(offer, paris_today().isoformat())
            or sorted_grids(offer["grids"])
        ),
        None,
    )
    return (lead["status"], lead["end"]) if lead else ("Sans grille", None)


def remove_grid(offer, target):
    updated = deepcopy(offer)
    updated["grids"] = [grid for grid in updated["grids"] if grid["id"] != target["id"]]
    for grid in updated["grids"]:
        if grid["previous"] == target["id"]:
            grid["previous"] = target["previous"]
        if grid["position"] == target["id"]:
            grid["position"] = None
        for link in ("replacement", "renewal"):
            if grid.get(link) == target["id"]:
                grid[link] = None
        if grid.get("draft_previous") == target["id"]:
            grid["draft_previous"] = target.get("previous")
        if target["id"] in grid.get("draft_renewal_sources", []):
            grid["draft_renewal_sources"] = [
                key for key in grid["draft_renewal_sources"] if key != target["id"]
            ]
    return updated


def price_fields(option):
    if option == "HSC":
        return tuple(
            key
            for key in PRICE_LABELS
            if key.startswith("abo_") or key.rsplit("_", 1)[0] in HSC_PERIODS
        )
    return tuple(
        key
        for key in PRICE_LABELS
        if key.rsplit("_", 1)[0] not in HSC_PERIODS
        and (option == "HP/HC" or not key.startswith("hc_"))
    )


def duplicate_offer(offer, code, name):
    copy = deepcopy(offer)
    copy.update(code=code, name=name)
    ids = {grid["id"]: identifier() for grid in copy["grids"]}
    for grid in copy["grids"]:
        grid.pop("margin", None)
        for link in ("replacement", "renewal"):
            if grid.get(link) in ids:
                grid[link] = ids[grid[link]]
        grid.update(
            id=ids[grid["id"]],
            previous=ids.get(grid["previous"]),
            position=ids.get(grid["position"]),
        )
    return copy


def matching(
    offer, grid, search, fluid, client, mode, option, status, day, dimensions=()
):
    text = " ".join(
        (offer["name"], offer["code"], offer["supplier"], grid["name"])
    ).casefold()
    attributes = (
        offer["fluid"],
        offer["client"],
        grid_mode(offer, grid),
        grid["status"],
    )
    filters = (fluid, client, mode, status)
    return (
        search.strip().casefold() in text
        and (
            not option
            and not dimensions
            or any(target_row(row, option, dimensions) for row in tariff_rows(grid))
        )
        and all(
            not selected or actual in selected
            for actual, selected in zip(attributes, filters)
        )
        and (
            not day or grid["start"] <= day and (not grid["end"] or day <= grid["end"])
        )
    )


def target_row(row, options, dimensions):
    return (not options or row["option"] in options) and (
        not dimensions or row["dimension"] in dimensions
    )


def apply_batch(offer, grid_ids, operation, value, fields, options=(), dimensions=()):
    updated = deepcopy(offer)
    for grid in updated["grids"]:
        if grid["id"] not in grid_ids:
            continue
        if operation not in ("variation", "absolute_delta", "absolute_value"):
            grid[operation] = value
            continue
        amount = decimal_value(value)
        for row in grid["rows"]:
            option = grid.get("option") or row["option"]
            if not target_row(
                {"option": option, "dimension": row["dimension"]}, options, dimensions
            ):
                continue
            for field in set(fields).intersection(price_fields(option)):
                if field not in row and operation != "absolute_value":
                    continue
                before = decimal_value(row.get(field, "0"))
                if operation == "variation":
                    after = before * (1 + amount / 100)
                elif operation == "absolute_delta":
                    after = before + amount
                else:
                    after = amount
                row[field] = price(after)
    validate(updated)
    return updated
