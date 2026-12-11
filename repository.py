"""Persistance et journal transactionnel des offres."""

from dataclasses import dataclass
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from domain import (
    STATUSES,
    identifier,
    normalize_offer,
    paris_today,
    remove_grid,
    validate,
)
from grid_margins import materialize_gross_margins


class ConflictError(ValueError):
    pass


@dataclass(frozen=True)
class Change:
    id: str
    revision: int | None
    data: dict
    action: str
    deleted: bool = False


class PostgresOffers:
    def __init__(self, dsn):
        self.dsn = dsn

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)

    def list(self):
        with self.connect() as connection:
            records = connection.execute(
                "SELECT id, revision, data FROM offers WHERE NOT deleted ORDER BY data->>'name', code"
            ).fetchall()
            for record in records:
                normalize_offer(record["data"])
            return records

    def install_renewal_offers(self):
        """Ajoute les offres de renouvellement au registre principal, une seule fois."""
        with self.connect() as conn:
            marker = conn.execute(
                "INSERT INTO workspace_data (kind, id, data) VALUES (%s, %s, %s) "
                "ON CONFLICT DO NOTHING RETURNING id",
                ("import", "electric-renewal-offers-v48", Jsonb({"installed": True})),
            ).fetchone()
            if not marker:
                return
            conn.execute("LOCK TABLE offers IN SHARE ROW EXCLUSIVE MODE")
            for suffix, option in (("BASE", "Base"), ("HPHC", "HP/HC")):
                code = f"RENOUV-ELEC-{suffix}"
                if conn.execute(
                    "SELECT 1 FROM offers WHERE lower(code)=lower(%s) LIMIT 1", (code,)
                ).fetchone():
                    continue
                offer = {
                    "code": code,
                    "name": f"Renouvellement Élec {option}",
                    "fluid": "Électricité",
                    "client": "Résidentiel",
                    "mode": "Fixe",
                    "months": 12,
                    "supplier": "À renseigner",
                    "grd": "À renseigner",
                    "market": "Française",
                    "renewal_only": True,
                    "grids": [
                        {
                            "id": identifier(),
                            "name": f"Renouvellement {option}",
                            "status": STATUSES[3],
                            "publish_status": STATUSES[1],
                            "mode": "Fixe",
                            "start": paris_today().isoformat(),
                            "end": None,
                            "previous": None,
                            "position": None,
                            "renewal": None,
                            "renewal_target": True,
                            "rows": [],
                            "note": f"Option prévue · {option}. Tarifs à renseigner avant publication.",
                        }
                    ],
                }
                offer_id, data = identifier(), Jsonb(offer)
                validate(offer)
                conn.execute(
                    "INSERT INTO offers (id, code, data) VALUES (%s, %s, %s)",
                    (offer_id, code, data),
                )
                conn.execute(
                    "INSERT INTO offer_history (offer_id, revision, action, data) VALUES (%s, 1, %s, %s)",
                    (offer_id, "Création de l’offre de renouvellement", data),
                )

    def history(self, offer_id=None):
        with self.connect() as connection:
            query = "SELECT event_id, offer_id, revision, data, action, happened_at FROM offer_history"
            if offer_id is not None:
                records = connection.execute(
                    query + " WHERE offer_id=%s ORDER BY event_id DESC", (offer_id,)
                ).fetchall()
            else:
                records = connection.execute(
                    query + " ORDER BY event_id DESC"
                ).fetchall()
            for record in records:
                normalize_offer(record["data"], record["happened_at"].date())
            return records

    def save(self, *changes):
        for change in changes:
            validate(change.data)
            for grid in change.data["grids"]:
                materialize_gross_margins(grid)
        with self.connect() as connection:
            for change in sorted(changes, key=lambda item: item.id):
                revision = 1 if change.revision is None else change.revision + 1
                values = (change.data["code"], Jsonb(change.data), change.deleted)
                if change.revision is None:
                    connection.execute(
                        "INSERT INTO offers (id, code, data, deleted) VALUES (%s, %s, %s, %s)",
                        (change.id, *values),
                    )
                else:
                    prior = connection.execute(
                        "SELECT data FROM offers WHERE id=%s AND revision=%s AND NOT deleted FOR UPDATE",
                        (change.id, change.revision),
                    ).fetchone()
                    if not prior:
                        raise ConflictError("Cette offre a changé. Rechargez la page.")
                    cursor = connection.execute(
                        "UPDATE offers SET code=%s, data=%s, deleted=%s, revision=%s "
                        "WHERE id=%s AND revision=%s AND NOT deleted",
                        (*values, revision, change.id, change.revision),
                    )
                    if cursor.rowcount != 1:
                        raise ConflictError(
                            "Une offre a changé depuis son chargement. Actualisez la page."
                        )
                connection.execute(
                    "INSERT INTO offer_history (offer_id, revision, action, data) VALUES (%s, %s, %s, %s)",
                    (change.id, revision, change.action, Jsonb(change.data)),
                )

    def delete_grid(self, record, grid):
        changes = [
            Change(
                str(record["id"]),
                record["revision"],
                remove_grid(record["data"], grid),
                f"Suppression de la grille · {grid['name']}",
            )
        ]
        for other in self.list():
            if other["id"] == record["id"]:
                continue
            changed = False
            for row in other["data"]["grids"]:
                if row.get("renewal") == grid["id"]:
                    row["renewal"] = None
                    changed = True
                pending = row.get("draft_renewal_sources", [])
                if grid["id"] in pending:
                    row["draft_renewal_sources"] = [
                        item for item in pending if item != grid["id"]
                    ]
                    changed = True
            if changed:
                changes.append(
                    Change(
                        str(other["id"]),
                        other["revision"],
                        other["data"],
                        f"Retrait des liens vers la grille · {grid['name']}",
                    )
                )
        self.save(*changes)

    def create(self, data, action="Création de l’offre"):
        self.save(Change(str(uuid4()), None, data, action))
