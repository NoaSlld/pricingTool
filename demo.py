"""Lance un registre PostgreSQL isolé avec des tarifs fictifs."""

import os
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from domain import (
    DIMENSIONS,
    HSC_PERIODS,
    STATUSES,
    identifier,
    paris_today,
    price,
    validate,
)
from pricing import validate_profile
from shared_costs import shared_snapshot
from ttc import sold_policy

ROOT = Path(__file__).resolve().parent
SCHEMA = "energie_pricing_demo"


def tariffs(options, revision, incoherent=False):
    for option in options:
        for index, dimension in enumerate(DIMENSIONS[option]):
            gas = option in ("T1", "T2")
            abo = 100 + 10 * index + 4 * revision + (95 if option == "T2" else 0)
            if incoherent and option == "Base" and dimension == "9":
                abo -= 18
            energy = Decimal(".090" if gas else ".152") + Decimal(".002") * (
                revision + index
            )
            periods = {
                "abo": Decimal(abo),
                **(
                    {
                        period: energy + adjustment
                        for period, adjustment in zip(
                            HSC_PERIODS,
                            map(
                                Decimal,
                                (".008", "-.015", "-.055", ".040", ".004", "-.043"),
                            ),
                            strict=True,
                        )
                    }
                    if option == "HSC"
                    else {"energy": energy}
                ),
            }
            if option == "HP/HC":
                periods.update(
                    energy=energy + Decimal(".025"), hc=energy - Decimal(".024")
                )
            yield {
                "option": option,
                "dimension": dimension,
                **{f"{key}_htt": price(value) for key, value in periods.items()},
                **{
                    f"{key}_ttc": price(value * Decimal("1.20"))
                    for key, value in periods.items()
                },
            }


def catalogue(today):
    commercial, portfolio, retired, draft = STATUSES
    specs = (
        (
            "GAZ-FIXE",
            "Azuréa Gaz Fixe",
            "Gaz",
            "Résidentiel",
            "Fixe",
            24,
            ("T1", "T2"),
            (
                (-850, -690, retired, "Historique éteint"),
                (
                    -330,
                    -100,
                    portfolio,
                    "Commercialisation terminée · clients en portefeuille",
                ),
                (-100, 12, commercial, "Échéance dans 12 jours"),
            ),
        ),
        (
            "GAZ-INDEX",
            "Nacre Gaz Index",
            "Gaz",
            "Professionnel",
            "Indexée",
            12,
            ("T1", "T2"),
            (
                (-20, 345, portfolio, "Renouvellement annuel"),
                (-8, None, commercial, "Nouveau lancement sans date de fin"),
                (30, 180, draft, "Prochaine grille en préparation"),
            ),
        ),
        (
            "ELEC-FIXE",
            "Sillage Élec Fixe",
            "Électricité",
            "Résidentiel",
            "Fixe",
            24,
            ("Base", "HP/HC"),
            (
                (-1100, -900, retired, "Historique éteint"),
                (-430, -130, portfolio, "Ancienne version en portefeuille"),
                (-130, 12, commercial, "Échéance le même jour qu’une grille gaz"),
            ),
        ),
        (
            "ELEC-INDEX",
            "Orée Élec Index",
            "Électricité",
            "Professionnel",
            "Indexée",
            12,
            ("Base", "HP/HC"),
            (
                (-180, -6, portfolio, "Commercialisation récemment échue"),
                (-6, None, commercial, "Lancement récent · anomalie Base 9 kVA"),
                (25, None, draft, "Brouillon de remplacement"),
            ),
        ),
        (
            "ELEC-HSC",
            "Minuit Élec HSC",
            "Électricité",
            "Résidentiel",
            "Fixe",
            12,
            ("HSC",),
            (
                (-310, -190, retired, "Ancien tarif super-creux éteint"),
                (-190, 26, commercial, "Six plages été/hiver · échéance dans 26 jours"),
                (27, None, draft, "Brouillon HSC"),
            ),
        ),
    )
    offers = {}
    for code, name, fluid, client, mode, months, options, history in specs:
        grids = []
        for revision, (start, end, status, note) in enumerate(history, start=1):
            rows = list(
                tariffs(options, revision, code == "ELEC-INDEX" and revision == 2)
            )
            components = {
                f"{row['option']} · {row['dimension']}": {
                    "fixed": {
                        "management": "32",
                        "supplier": str(8 + revision),
                        "bad_debt": "10",
                    },
                    "variable": {
                        "cee": "6",
                        "origin": "2",
                        **(
                            {"sourcing": "94", "re": "3", "capacity": "4"}
                            if fluid == "Électricité"
                            else {"ce": "3", "cpb": "4", "network": "12"}
                        ),
                    },
                    "taxes": {
                        "fixed_tax": "0",
                        "unit_tax": "0",
                        "vat_fixed": "20",
                        "vat_energy": "20",
                    },
                }
                for row in rows
            }
            grids.append(
                {
                    "id": identifier(),
                    "name": f"{code} v{revision}",
                    "mode": mode,
                    "status": status,
                    "start": (today + timedelta(days=start)).isoformat(),
                    "end": (today + timedelta(days=end)).isoformat()
                    if end is not None
                    else None,
                    "previous": None,
                    "position": None,
                    "renewal": None,
                    "index_gap": ("-5 % PRVG" if fluid == "Gaz" else "-4 % TRVe")
                    if mode == "Indexée"
                    else "",
                    "note": f"Démonstration · {note}",
                    "rows": rows,
                    "components": components,
                }
            )
        offers[code] = {
            "code": f"DEMO-{code}",
            "name": name,
            "fluid": fluid,
            "client": client,
            "mode": mode,
            "months": months,
            "supplier": "Fournisseur Démo",
            "grd": "Réseau gaz Démo" if fluid == "Gaz" else "Réseau élec Démo",
            "market": "Française" if client == "Résidentiel" else "Coin",
            "grids": grids,
        }
    for code, old_index, new_index in (
        ("GAZ-FIXE", 0, 1),
        ("ELEC-FIXE", 0, 1),
        ("ELEC-FIXE", 1, 2),
        ("ELEC-INDEX", 0, 1),
        ("ELEC-HSC", 0, 1),
    ):
        grids = offers[code]["grids"]
        old, fresh = grids[old_index], grids[new_index]
        fresh["previous"] = old["id"]

    renewal, _, _ = offers["GAZ-INDEX"]["grids"]
    renewal["renewal_target"] = True
    offers["GAZ-FIXE"]["grids"][1]["renewal"] = renewal["id"]
    offers["ELEC-INDEX"]["grids"][2].update(
        draft_previous=offers["ELEC-INDEX"]["grids"][1]["id"], publish_status=commercial
    )
    return list(offers.values())


def profiles():
    for name, fluid, option, dimension, volume, share in (
        ("Appartement gaz", "Gaz", "T1", "Z1", "3", "0"),
        ("Maison gaz", "Gaz", "T2", "Z4", "12", "0"),
        ("Appartement élec", "Électricité", "Base", "6", "4", "0"),
        ("Maison HP/HC", "Électricité", "HP/HC", "9", "8", "40"),
    ):
        yield {
            "name": name,
            "fluid": fluid,
            "option": option,
            "dimension": dimension,
            "volume": volume,
            "hc_share": share,
        }


def market_fixtures(today):
    for offset, perturbation in ((-180, 0), (-30, 2), (25, 4)):
        day = (today + timedelta(days=offset)).isoformat()

        for kind, values in (
            ("Accise électricité", {"excise": str(23 + perturbation)}),
            ("Accise gaz", {"excise": str(9 + perturbation)}),
            ("Capacité", {"capacity": str(4 + perturbation)}),
        ):
            yield (
                "shared_cost",
                f"{kind}:{day}",
                {"kind": kind, "date": day, "values": values},
            )

        yield (
            "shared_cost",
            f"TURPE:{day}",
            {
                "kind": "TURPE",
                "date": day,
                "cta_rate": "15",
                "rows": {
                    dimension: {
                        "network_fixed": str(38 + i * 5 + perturbation),
                        "network_base": str(38 + i + perturbation),
                        "network_hp": str(42 + i + perturbation),
                        "network_hc": str(27 + i + perturbation),
                        **{
                            f"network_{period}": str(20 + i + 3 * rank + perturbation)
                            for rank, period in enumerate(HSC_PERIODS)
                        },
                    }
                    for i, dimension in enumerate(DIMENSIONS["Base"])
                },
            },
        )
        yield (
            "shared_cost",
            f"ATRT:{day}",
            {
                "kind": "ATRT",
                "date": day,
                "rows": {
                    f"{option}:{zone}": {
                        "atrt": price(
                            Decimal(".003") + Decimal(".0001") * (index + perturbation)
                        )
                    }
                    for option in ("T1", "T2")
                    for index, zone in enumerate(DIMENSIONS[option])
                },
            },
        )
        yield (
            "shared_cost",
            f"ATRD:{day}",
            {
                "kind": "ATRD",
                "date": day,
                "rows": {
                    "T1": {"atrd_fixed": "42", "atrd_variable": str(24 + perturbation)},
                    "T2": {
                        "atrd_fixed": "115",
                        "atrd_variable": str(18 + perturbation),
                    },
                },
            },
        )
        for fluid, values in (
            (
                "Électricité",
                {
                    "cee": "6",
                    "re": "3",
                    "origin": "2",
                    "sourcing": str(94 + perturbation),
                },
            ),
            (
                "Gaz",
                {
                    "cee": "6",
                    "ce": "3",
                    "cpb": "4",
                    "origin": str(2 + perturbation),
                    "sourcing": "42.74",
                },
            ),
        ):
            yield (
                "market_costs",
                f"{fluid}:{day}",
                {"fluid": fluid, "date": day, "values": values},
            )

    for fluid, kind in (("Électricité", "electric_ttc"), ("Gaz", "gas_ttc")):
        yield kind, "main", sold_policy(fluid)

    for name, days, recurrence in (
        ("Révision des coûts Démo", 12, None),
        ("Contrôle trimestriel Démo", 12, {"interval": 3, "unit": "mois"}),
    ):
        yield (
            "calendar",
            identifier(),
            {
                "name": name,
                "date": (today + timedelta(days=days)).isoformat(),
                "scope": "Démonstration",
                "source": "",
                "detail": "",
                "recurrence": recurrence,
            },
        )


def seed_catalogue(connect, *, only_empty=True):
    """Charge une seule fois les exemples dans le registre courant."""
    with connect() as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", ("pricing-fixtures",)
        )
        if conn.execute(
            "SELECT 1 FROM workspace_data WHERE kind='demo' AND id='catalogue'"
        ).fetchone():
            return
        conn.execute("LOCK TABLE offers IN SHARE ROW EXCLUSIVE MODE")
        existing = conn.execute("SELECT 1 FROM offers LIMIT 1").fetchone()
        if existing and only_empty:
            return
        profiles_available = conn.execute(
            "SELECT 1 FROM customer_profiles LIMIT 1"
        ).fetchone()
        market_available = conn.execute(
            "SELECT 1 FROM workspace_data WHERE kind <> 'import' LIMIT 1"
        ).fetchone()
        load_fixtures(
            conn,
            paris_today(),
            include_profiles=not profiles_available,
            include_market=not existing and not market_available,
        )


def load_fixtures(conn, today, *, include_profiles, include_market):
    for offer in catalogue(today):
        validate(offer)
        offer_id, data = identifier(), Jsonb(offer)
        conn.execute(
            "INSERT INTO offers (id, code, data) VALUES (%s, %s, %s)",
            (offer_id, offer["code"], data),
        )
        conn.execute(
            "INSERT INTO offer_history (offer_id, revision, action, data) VALUES (%s, 1, %s, %s)",
            (offer_id, "Catalogue de démonstration", data),
        )
    for profile in profiles() if include_profiles else ():
        validate_profile(profile)
        conn.execute(
            "INSERT INTO customer_profiles (id, data) VALUES (%s, %s)",
            (identifier(), Jsonb(profile)),
        )
    for kind, key, entry in market_fixtures(today) if include_market else ():
        values = (kind, key, Jsonb(entry))
        conn.execute(
            "INSERT INTO workspace_data (kind, id, data) VALUES (%s, %s, %s)",
            values,
        )
        conn.execute(
            "INSERT INTO workspace_history (kind, id, revision, data) VALUES (%s, %s, 1, %s)",
            values,
        )
    conn.execute(
        "INSERT INTO workspace_data (kind, id, data) VALUES ('demo', 'catalogue', %s)",
        (Jsonb({"created": today.isoformat()}),),
    )


def complete_profitability_examples(connect):
    """Complète les offres fictives sans modifier les offres ni les barèmes de travail."""
    with connect() as conn:
        initial = conn.execute(
            "SELECT data FROM workspace_data WHERE kind='demo' AND id='catalogue'"
        ).fetchone()
        if not initial:
            return
        marker = conn.execute(
            "INSERT INTO workspace_data (kind, id, data) VALUES ('demo', 'profitability-v51', %s) "
            "ON CONFLICT DO NOTHING RETURNING id",
            (Jsonb({"completed": True}),),
        ).fetchone()
        if not marker:
            return
        created = date.fromisoformat(initial["data"]["created"])
        synthetic = [
            {"data": value}
            for kind, _, value in market_fixtures(created)
            if kind == "shared_cost"
        ]
        offers = conn.execute(
            "SELECT id, revision, data FROM offers WHERE NOT deleted AND code = ANY(%s) ORDER BY id FOR UPDATE",
            ([offer["code"] for offer in catalogue(created)],),
        ).fetchall()
        for record in offers:
            offer = record["data"]
            schedules = shared_snapshot(
                synthetic, offer["fluid"], created.isoformat(), {}
            )
            changed = False
            for grid in offer["grids"]:
                existing = grid.get("shared_costs", {})
                if additions := {
                    kind: value
                    for kind, value in schedules.items()
                    if kind not in existing
                }:
                    grid["shared_costs"] = {**additions, **existing}
                    changed = True
                if offer["fluid"] == "Gaz":
                    for line in grid.get("components", {}).values():
                        if "sourcing" not in line["variable"]:
                            line["variable"]["sourcing"] = "42.74"
                            changed = True
            if changed:
                revision = record["revision"] + 1
                value = Jsonb(offer)
                conn.execute(
                    "UPDATE offers SET data=%s, revision=%s WHERE id=%s",
                    (value, revision, record["id"]),
                )
                conn.execute(
                    "INSERT INTO offer_history (offer_id, revision, action, data) VALUES (%s, %s, %s, %s)",
                    (
                        record["id"],
                        revision,
                        "Complément fictif pour la matrice de rentabilité",
                        value,
                    ),
                )
        if not offers:
            return
        known = [
            row["data"] for row in conn.execute("SELECT data FROM customer_profiles")
        ]
        base_profiles = [
            profile for profile in profiles() if profile["option"] != "HP/HC"
        ]
        base_profiles.append(
            {
                "name": "Maison élec Base (démo)",
                "fluid": "Électricité",
                "option": "Base",
                "dimension": "9",
                "volume": "8",
                "hc_share": "0",
            }
        )
        for profile in base_profiles:
            fields = ("fluid", "option", "dimension")
            if any(
                all(item[field] == profile[field] for field in fields) for item in known
            ):
                continue
            try:
                validate_profile(profile)
            except ValueError:
                continue
            conn.execute(
                "INSERT INTO customer_profiles (id, data) VALUES (%s, %s)",
                (identifier(), Jsonb(profile)),
            )


def initialize(dsn, today=None):
    today = today or paris_today()
    options = conninfo_to_dict(dsn).get("options", "")
    demo_dsn = make_conninfo(dsn, options=f"{options} -c search_path={SCHEMA}".strip())
    with psycopg.connect(demo_dsn, connect_timeout=5) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (SCHEMA,))
        exists = conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0]
        if exists:
            marked = conn.execute(
                "SELECT to_regclass(%s)", (f"{SCHEMA}.workspace_data",)
            ).fetchone()[0]
            if (
                not marked
                or not conn.execute(
                    "SELECT 1 FROM workspace_data WHERE kind='demo' AND id='catalogue'"
                ).fetchone()
            ):
                raise ValueError(
                    f"Le schéma {SCHEMA} existe déjà sans marqueur de démonstration."
                )
            return demo_dsn

        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(SCHEMA)))
        for filename in ("schema.sql", "schema_v2.sql", "schema_v3.sql"):
            ddl = (ROOT / filename).read_text(encoding="utf-8").strip()
            conn.execute(ddl.removeprefix("BEGIN;").removesuffix("COMMIT;"))
        load_fixtures(conn, today, include_profiles=True, include_market=True)
    return demo_dsn


def main():
    if not (dsn := os.environ.get("DATABASE_URL")):
        sys.exit("Renseignez DATABASE_URL avec la connexion PostgreSQL.")
    try:
        demo_dsn = initialize(dsn)
    except psycopg.Error as error:
        sys.exit(f"Initialisation PostgreSQL impossible ({type(error).__name__}).")
    except ValueError as error:
        sys.exit(str(error))
    print("Catalogue de démonstration · http://127.0.0.1:8502", flush=True)
    env = {**os.environ, "DATABASE_URL": demo_dsn, "PRICING_DEMO": "1"}
    raise SystemExit(
        subprocess.call(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(ROOT / "app.py"),
                "--server.address",
                "127.0.0.1",
                "--server.port",
                "8502",
            ],
            cwd=ROOT,
            env=env,
        )
    )


if __name__ == "__main__":
    main()
