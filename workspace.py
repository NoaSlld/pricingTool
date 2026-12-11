"""Référentiels et données du portefeuille avec journal transactionnel."""

from psycopg.types.json import Jsonb

from repository import ConflictError


class Workspace:
    def __init__(self, connect):
        self.connect = connect

    def list(self, kind):
        with self.connect() as connection:
            return connection.execute(
                "SELECT id, revision, data FROM workspace_data WHERE kind=%s AND data->>'deleted' IS DISTINCT FROM 'true' ORDER BY id",
                (kind,),
            ).fetchall()

    def effective_references(self, day):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT current.data FROM workspace_data AS current
                LEFT JOIN workspace_history AS history
                    ON (history.kind, history.id, history.revision) =
                       (current.kind, current.id, current.revision)
                WHERE current.kind = 'reference'
                  AND current.data->>'deleted' IS DISTINCT FROM 'true'
                  AND current.data->>'date' <= %s
                ORDER BY current.data->>'date' DESC, history.event_id DESC NULLS LAST, current.id DESC
                """,
                (day,),
            ).fetchall()
        return [row["data"] for row in rows]

    def allow_auth_attempt(self, scope, limit, seconds):
        with self.connect() as connection:
            row = connection.execute(
                """
                INSERT INTO workspace_data(kind,id,data)
                VALUES ('auth_rate', %s, jsonb_build_object('count', 1, 'since', extract(epoch from now())))
                ON CONFLICT (kind,id) DO UPDATE SET data =
                    CASE WHEN (workspace_data.data->>'since')::numeric <= extract(epoch from now()) - %s
                    THEN excluded.data
                    ELSE jsonb_set(workspace_data.data, '{count}', to_jsonb((workspace_data.data->>'count')::int + 1))
                    END
                WHERE (workspace_data.data->>'since')::numeric <= extract(epoch from now()) - %s
                    OR (workspace_data.data->>'count')::int < %s
                RETURNING id
                """,
                (scope, seconds, seconds, limit),
            ).fetchone()
            return row is not None

    def get(self, kind, key):
        with self.connect() as connection:
            return connection.execute(
                "SELECT id, revision, data FROM workspace_data WHERE kind=%s AND id=%s",
                (kind, key),
            ).fetchone()

    def history(self, kind):
        with self.connect() as connection:
            return connection.execute(
                "SELECT id,revision,data,recorded_at FROM workspace_history WHERE kind=%s ORDER BY event_id DESC",
                (kind,),
            ).fetchall()

    def put(self, kind, key, data, revision=None):
        with self.connect() as connection:
            if revision is None:
                connection.execute(
                    "INSERT INTO workspace_data(kind,id,data) VALUES (%s,%s,%s)",
                    (kind, key, Jsonb(data)),
                )
            else:
                result = connection.execute(
                    "UPDATE workspace_data SET data=%s, revision=revision+1 WHERE kind=%s AND id=%s AND revision=%s",
                    (Jsonb(data), kind, key, revision),
                )
                if result.rowcount != 1:
                    raise ConflictError("La donnée a changé depuis son chargement.")
            connection.execute(
                "INSERT INTO workspace_history(kind,id,revision,data) VALUES (%s,%s,%s,%s)",
                (kind, key, (revision or 0) + 1, Jsonb(data)),
            )

    def import_market_history(self, entries):
        """Insère le lot une fois, avec le journal, sans écraser les dates existantes."""
        with self.connect() as connection:
            claimed = connection.execute(
                "INSERT INTO workspace_data(kind,id,data) VALUES (%s,%s,%s) "
                "ON CONFLICT DO NOTHING RETURNING id",
                ("import", "market-history-v39", Jsonb({"imported": True})),
            ).fetchone()
            if not claimed:
                return
            existing = {
                (row["data"]["kind"], row["data"]["date"])
                for row in connection.execute(
                    "SELECT data FROM workspace_data WHERE kind=%s", ("reference",)
                )
            }
            for entry in entries:
                pair = entry["kind"], entry["date"]
                if pair in existing:
                    continue
                key = f"csv-v39-{pair[0]}-{pair[1]}"
                body = Jsonb(entry)
                connection.execute(
                    "INSERT INTO workspace_data(kind,id,data) VALUES (%s,%s,%s)",
                    ("reference", key, body),
                )
                connection.execute(
                    "INSERT INTO workspace_history(kind,id,revision,data) VALUES (%s,%s,1,%s)",
                    ("reference", key, body),
                )
