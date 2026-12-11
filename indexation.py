"""Application des références HT et journalisation des nouvelles échéances."""

import hashlib
import json
import os
import re
from copy import deepcopy

from domain import (
    STATUSES,
    decimal_value,
    family,
    grid_mode,
    paris_today,
    price,
    tariff_rows,
)
from market import reference_records
from market_rates import rate_rows
from repository import Change, ConflictError, PostgresOffers
from shared_costs import shared_snapshot
from ttc import calculated_row, standard_policy
from workspace import Workspace

INDEX = re.compile(
    r"\s*([+−-]?[0-9]+(?:[.,][0-9]+)?)\s*%\s*(TRVE|PRVG)\s*", re.IGNORECASE
)


def indexed_prices(grid, benchmark, multiplier, policy):
    reference = {
        (row["option"], row.get("dimension", "")): row for row in rate_rows(benchmark)
    }
    out = []
    for row in tariff_rows(grid):
        option, dimension = row["option"], row["dimension"]
        ref = reference.get((option, dimension)) or reference.get((option, ""))
        if not ref:
            raise ValueError(f"{option} · {dimension} absent de la référence.")
        fields = {
            "energy_htt": "avg_ht" if benchmark["kind"] == "PRVG" else "energy_htt"
        }
        if option == "HP/HC":
            fields["hc_htt"] = "hc_htt"
        if any(ref.get(field) in ("", None) for field in fields.values()):
            raise ValueError(
                f"Prix variable HT manquant dans la référence · {option} · {dimension}."
            )
        if "abo_htt" not in row:
            raise ValueError(f"Abonnement HTT manquant · {option} · {dimension}.")
        values = {key: value for key, value in row.items() if not key.endswith("_ttc")}
        values.update(
            {
                dest: price(decimal_value(ref[src]) * multiplier)
                for dest, src in fields.items()
            }
        )
        out.append(calculated_row(values, policy))
    return out


def apply_indexation(repository, workspace, today=None):
    today = today or paris_today()
    current_day = today.isoformat()
    records = repository.list()
    earliest = min(
        (
            max(grid["start"], (grid.get("indexation") or {}).get("reference_date", ""))
            for record in records
            for grid in record["data"]["grids"]
            if eligible(record["data"], grid, current_day)
        ),
        default=None,
    )
    if earliest is None:
        return []
    references = reference_records(workspace, today)
    schedules = workspace.list("shared_cost")
    settings = {key: workspace.get(key, "main") for key in ("gas_ttc", "electric_ttc")}
    results = []
    for day in sorted({ref["date"] for ref in references if ref["date"] >= earliest}):
        results.extend(
            apply_reference_day(
                repository, records, schedules, settings, day, references, current_day
            )
        )
    return results


def eligible(offer, grid, day):
    return (
        grid_mode(offer, grid) == "Indexée"
        and grid["status"] in STATUSES[:2]
        and grid["start"] <= day
        and not (grid["status"] == STATUSES[0] and grid["end"] and grid["end"] < day)
    )


def apply_reference_day(
    repository, records, schedules, settings, day, refs, current_day
):
    statuses = []
    for record in records:
        updated = deepcopy(record["data"])
        fluid = family(updated["fluid"])
        kind, config = (
            ("PRVG", "gas_ttc") if fluid == "Gaz" else ("TRVe", "electric_ttc")
        )
        stored = settings[config]
        for grid in updated["grids"]:
            if not eligible(updated, grid, current_day) or grid["start"] > day:
                continue
            match = INDEX.fullmatch(grid.get("index_gap") or "")
            if not match or match[2].casefold() != kind.casefold():
                continue
            latest = next(
                (ref for ref in refs if ref["kind"] == kind and ref["date"] == day),
                None,
            )
            if latest is None:
                continue
            marker = grid.get("indexation") or {}
            signature = hashlib.sha256(
                json.dumps([latest, grid["index_gap"]], sort_keys=True).encode()
            ).hexdigest()
            if (
                marker.get("reference_date", "") > latest["date"]
                or marker.get("signature") == signature
            ):
                continue
            name = f"{updated['name']} · {grid['name']}"
            prior = grid.get("ttc_policy") or {}
            rules = standard_policy(
                fluid, stored["data"] if stored else prior, prior.get("fta")
            )
            rules["fta_by_power"] = prior.get("fta_by_power", {})
            rules["shared"] = shared_snapshot(schedules, fluid, latest["date"], {})
            try:
                rows = indexed_prices(
                    grid,
                    latest,
                    1 + decimal_value(match[1].replace("−", "-")) / 100,
                    rules,
                )
            except ValueError as exc:
                statuses.append(
                    {
                        "Grille": name,
                        "Indice": f"{kind} · {latest['date']}",
                        "État": str(exc),
                    }
                )
                continue
            grid.update(rows=rows, ttc_policy=rules, shared_costs=rules["shared"])
            grid.pop("option", None)
            grid["indexation"] = {
                "reference_date": latest["date"],
                "kind": kind,
                "signature": signature,
            }
            statuses.append(
                {
                    "Grille": name,
                    "Indice": f"{kind} · {latest['date']}",
                    "État": "Appliqué",
                }
            )
        if updated != record["data"]:
            try:
                repository.save(
                    Change(
                        str(record["id"]),
                        record["revision"],
                        updated,
                        "Indexation automatique des prix",
                    )
                )
                record["data"] = updated
                record["revision"] += 1
            except ConflictError:
                statuses.append(
                    {
                        "Grille": updated["name"],
                        "Indice": kind,
                        "État": "Modification concurrente. Nouvel essai au prochain passage.",
                    }
                )
    return statuses


if __name__ == "__main__":
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("Configurez DATABASE_URL.")
    repository = PostgresOffers(dsn)
    for result in apply_indexation(repository, Workspace(repository.connect)):
        print(" · ".join(result.values()))
