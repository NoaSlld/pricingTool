"""Succession des grilles commerciales et des grilles de renouvellement."""

import re
from copy import deepcopy
from datetime import date

from domain import identifier, paris_today


def next_name(name, grids):
    match = re.fullmatch(r"(.*) v([0-9]+)", name, re.IGNORECASE)
    base, number = (match[1], int(match[2]) + 1) if match else (name, 2)
    used = {grid["name"].casefold() for grid in grids}
    while f"{base} v{number}".casefold() in used:
        number += 1
    return f"{base} v{number}"


def new_successor(offer, old, updated, keep_id=False):
    fresh = deepcopy(updated)
    if not keep_id:
        fresh["id"] = identifier()
    fresh["previous"] = old["id"]
    fresh.pop("replacement", None)
    fresh.pop("commercial_switch", None)
    fresh.pop("margin", None)
    fresh.pop("renewal_cycle", None)
    new_grid = date.fromisoformat(fresh["start"])
    if new_grid < date.fromisoformat(old["start"]):
        raise ValueError(
            "La nouvelle grille doit commencer à la date de la grille précédente ou après."
        )
    result = deepcopy(offer)
    result["grids"].append(fresh)
    return result, fresh


def evolve_batch(before, proposed, operation, today=None):
    if operation == "status":
        return proposed
    today = today or paris_today()
    output = deepcopy(before)
    for old, changed in zip(before["grids"], proposed["grids"]):
        if old == changed:
            continue
        changed = deepcopy(changed)
        changed["name"] = next_name(old["name"], output["grids"])
        if operation != "start":
            changed["start"] = max(old["start"], today.isoformat())
            if changed.get("end") and changed["end"] < changed["start"]:
                changed["end"] = None
        output, _ = new_successor(output, old, changed)
    return output
