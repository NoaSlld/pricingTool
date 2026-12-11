"""Persistance des profils clients types dans PostgreSQL."""

from psycopg.types.json import Jsonb

from domain import identifier
from pricing import validate_profile
from repository import ConflictError


class PostgresProfiles:
    def __init__(self, connect):
        self.connect = connect

    def list(self):
        with self.connect() as connection:
            return connection.execute(
                "SELECT id, revision, data FROM customer_profiles ORDER BY lower(data->>'name'), id"
            ).fetchall()

    def save(self, profile, record=None):
        validate_profile(profile)
        with self.connect() as connection:
            if record is None:
                connection.execute(
                    "INSERT INTO customer_profiles (id, data) VALUES (%s, %s)",
                    (identifier(), Jsonb(profile)),
                )
            else:
                result = connection.execute(
                    "UPDATE customer_profiles SET data=%s, revision=revision+1 WHERE id=%s AND revision=%s",
                    (Jsonb(profile), record["id"], record["revision"]),
                )
                if result.rowcount != 1:
                    raise ConflictError("Ce profil a changé depuis son chargement.")

    def delete(self, record):
        with self.connect() as connection:
            deleted = connection.execute(
                "DELETE FROM customer_profiles WHERE id=%s AND revision=%s",
                (record["id"], record["revision"]),
            )
            if deleted.rowcount != 1:
                raise ConflictError("Ce profil a changé depuis son chargement.")
