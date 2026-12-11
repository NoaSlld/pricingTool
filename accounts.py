"""Connexion locale par mot de passe et contrôle des accès."""

import argparse
import hashlib
import hmac
import os
import re
import secrets
from datetime import UTC, datetime
from getpass import getpass

import psycopg
import streamlit as st

from domain import identifier

ROLES = ("base", "pricing", "admin")


def email_address(value):
    email = str(value).strip().lower()
    if (
        not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@alterna-energie\.fr", email)
        or len(email) > 254
    ):
        raise ValueError("Utilisez une adresse @alterna-energie.fr.")
    return email


def utc_now():
    return datetime.now(UTC)


def audit(workspace, email, action):
    workspace.put(
        "account_audit",
        identifier(),
        {"email": email, "action": action, "date": utc_now().isoformat()},
    )


def valid_session(record, binding, issued, expiry, now):
    if not record:
        return False
    data = record["data"]
    return (
        data["status"] == "active"
        and data["role"] in ROLES
        and hmac.compare_digest(account_binding(data), binding)
        and issued > data.get("revoked", 0)
        and issued <= now + 60
        and now < expiry
    )


def password_digest(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, dklen=32, maxmem=160 * 1024**2
    ).hex()


def password_record(password):
    if not 12 <= len(password) <= 128:
        raise ValueError("Le mot de passe doit contenir de 12 à 128 caractères.")
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "digest": password_digest(password, salt)}


def verify_password(password, stored):
    if not 1 <= len(password) <= 128:
        return False
    salt = bytes.fromhex(stored["salt"]) if stored else bytes(16)
    candidate = password_digest(password, salt)
    return bool(stored) and hmac.compare_digest(candidate, stored["digest"])


def account_binding(data):
    stored = data.get("password")
    return hashlib.sha256(stored["digest"].encode()).hexdigest() if stored else ""


def signup(workspace, email, password, confirm):
    address = email_address(email)
    if password != confirm:
        raise ValueError("Les deux mots de passe doivent correspondre.")
    if not workspace.allow_auth_attempt("signup", 10, 60):
        raise ValueError("Trop de demandes. Réessayez dans une minute.")
    credentials = password_record(password)
    try:
        workspace.put(
            "accounts",
            address,
            {
                "role": "base",
                "status": "pending",
                "revoked": 0,
                "password": credentials,
            },
        )
    except psycopg.errors.UniqueViolation:
        return
    audit(workspace, address, "Demande de compte")


def authenticate(workspace, email, password):
    message = "Adresse ou mot de passe incorrect."
    address = email_address(email)
    if not workspace.allow_auth_attempt("login", 30, 60):
        raise ValueError("Trop de connexions. Réessayez dans une minute.")
    record = workspace.get("accounts", address)
    if record and not workspace.allow_auth_attempt("login:" + address, 8, 600):
        raise ValueError("Trop de tentatives. Réessayez dans quelques minutes.")
    if not verify_password(
        password, record["data"].get("password") if record else None
    ):
        if record:
            audit(workspace, address, "Échec de connexion")
        raise ValueError(message)
    data = record["data"]
    if data["status"] != "active":
        audit(workspace, address, "Accès refusé · compte en attente ou désactivé")
        raise ValueError("Ce compte attend une approbation ou est désactivé.")
    issued = utc_now().timestamp()
    workspace.put(
        "accounts",
        address,
        {**data, "last_login": utc_now().isoformat()},
        record["revision"],
    )
    audit(workspace, address, "Connexion")
    return {
        "role": data["role"],
        "email": address,
        "binding": account_binding(data),
        "issued": issued,
        "expiry": issued + 8 * 60 * 60,
    }


def current_actor(workspace):
    if (
        os.environ.get("PRICING_DEMO") == "1"
        or os.environ.get("PRICING_LOCAL_DEV") == "1"
    ) and st.get_option("server.address") in ("127.0.0.1", "::1", "localhost"):
        return {"role": "admin", "local": True}
    actor = st.session_state.get("_pricing_actor")
    if actor and not actor.get("local"):
        record = workspace.get("accounts", actor["email"])
        if valid_session(
            record,
            actor["binding"],
            actor["issued"],
            actor["expiry"],
            utc_now().timestamp(),
        ):
            if st.sidebar.button("Se déconnecter"):
                st.session_state.pop("_pricing_actor", None)
                audit(workspace, actor["email"], "Déconnexion")
                st.rerun()
            return {**actor, "role": record["data"]["role"]}
        st.session_state.pop("_pricing_actor", None)
        st.warning("Session expirée ou révoquée. Reconnectez-vous.")

    st.title("Énergie Pricing")
    login, registration = st.tabs(("Connexion", "Créer un compte"))
    with login, st.form("account-login", clear_on_submit=True):
        email = st.text_input("Adresse professionnelle", max_chars=254)
        password = st.text_input("Mot de passe", type="password", max_chars=128)
        if st.form_submit_button("Se connecter", type="primary"):
            try:
                st.session_state["_pricing_actor"] = authenticate(
                    workspace, email, password
                )
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    with registration, st.form("account-registration", clear_on_submit=True):
        st.caption("Adresse @alterna-energie.fr. Le compte est soumis à approbation.")
        email = st.text_input("Adresse professionnelle", max_chars=254)
        password = st.text_input(
            "Choisir un mot de passe", type="password", max_chars=128
        )
        confirm = st.text_input(
            "Confirmer le mot de passe", type="password", max_chars=128
        )
        if st.form_submit_button("Demander un compte", type="primary"):
            try:
                signup(workspace, email, password, confirm)
                st.success(
                    "Si cette adresse est disponible, la demande a été transmise à l’administrateur."
                )
            except ValueError as exc:
                st.error(str(exc))
    return None


@st.fragment(run_every="30s")
def check_session(workspace):
    actor = st.session_state.get("_pricing_actor")
    if not actor or actor.get("local"):
        return
    try:
        record = workspace.get("accounts", actor["email"])
        still_valid = valid_session(
            record,
            actor["binding"],
            actor["issued"],
            actor["expiry"],
            utc_now().timestamp(),
        )
    except psycopg.Error:
        still_valid = False
    if not still_valid or record["data"]["role"] != actor["role"]:
        st.rerun(scope="app")


def write_actor(workspace):
    actor = st.session_state.get("_pricing_actor")
    if actor and actor.get("local"):
        return actor
    if not actor:
        raise ValueError("Session indisponible.")
    record = workspace.get("accounts", actor["email"])
    if not valid_session(
        record,
        actor["binding"],
        actor["issued"],
        actor["expiry"],
        utc_now().timestamp(),
    ):
        raise ValueError("Session expirée ou révoquée.")
    if record["data"]["role"] not in ("admin", "pricing"):
        raise ValueError("Compte en lecture seule.")
    return {**actor, "role": record["data"]["role"]}


def manage_accounts(workspace, persist):
    current = write_actor(workspace)
    if current["role"] != "admin":
        st.stop()
    with st.popover("Créer un compte", icon=":material/add:", type="primary"):
        email = st.text_input("Adresse professionnelle")
        password = st.text_input("Mot de passe initial", type="password", max_chars=128)
        if st.button("Créer la demande"):

            def create():
                addr = email_address(email)
                if workspace.get("accounts", addr):
                    raise ValueError("Ce compte existe déjà.")
                workspace.put(
                    "accounts",
                    addr,
                    {
                        "role": "base",
                        "status": "pending",
                        "revoked": 0,
                        "password": password_record(password),
                    },
                )
                audit(
                    workspace, current.get("email", "local"), f"Demande créée · {addr}"
                )

            persist(create)
    records = {record["id"]: record for record in workspace.list("accounts")}
    if not records:
        st.info("Aucune demande de compte.")
        return
    email = st.selectbox("Compte", list(records))
    record = records[email]
    data = record["data"]
    st.caption(f"Dernière connexion · {data.get('last_login', '—')}")
    if email != current.get("email"):
        a, b, c = st.columns(3)
        role = a.selectbox("Rôle", ROLES, index=ROLES.index(data["role"]))
        states = ("pending", "active", "disabled")
        status = b.selectbox(
            "État",
            states,
            index=states.index(data["status"]),
            format_func={
                "pending": "En attente",
                "active": "Actif",
                "disabled": "Désactivé",
            }.__getitem__,
        )

        def update(revoke=False):
            if write_actor(workspace)["role"] != "admin":
                raise ValueError("Droits administrateur requis.")
            changed = dict(data) if revoke else {**data, "role": role, "status": status}
            if revoke or status == "disabled":
                changed["revoked"] = utc_now().timestamp()
            workspace.put("accounts", email, changed, record["revision"])
            audit(
                workspace,
                current.get("email", "local"),
                f"{'Déconnexion forcée' if revoke else 'Compte modifié'} · {email}",
            )

        if c.button("Enregistrer le compte", type="primary"):
            persist(update)
        if c.button("Forcer la déconnexion"):
            persist(lambda: update(True))
        with st.popover("Réinitialiser le mot de passe"):
            replacement = st.text_input(
                "Nouveau mot de passe", type="password", max_chars=128
            )
            if st.button("Enregistrer le mot de passe"):

                def reset():
                    if write_actor(workspace)["role"] != "admin":
                        raise ValueError("Droits administrateur requis.")
                    workspace.put(
                        "accounts",
                        email,
                        {
                            **data,
                            "password": password_record(replacement),
                            "revoked": utc_now().timestamp(),
                        },
                        record["revision"],
                    )
                    audit(
                        workspace,
                        current.get("email", "local"),
                        f"Mot de passe réinitialisé · {email}",
                    )

                persist(reset)
    st.subheader("Historique du compte")
    events = [
        entry["data"]
        for entry in workspace.list("account_audit")
        if entry["data"]["email"] == email
    ]
    st.dataframe(
        sorted(events, key=lambda row: row["date"], reverse=True), hide_index=True
    )


def bootstrap(workspace, email, password):
    address = email_address(email)
    record = workspace.get("accounts", address)
    workspace.put(
        "accounts",
        address,
        {
            **(record["data"] if record else {}),
            "role": "admin",
            "status": "active",
            "revoked": utc_now().timestamp(),
            "password": password_record(password),
        },
        record["revision"] if record else None,
    )
    audit(workspace, address, "Initialisation du mot de passe administrateur")


def main():
    from repository import PostgresOffers
    from workspace import Workspace

    parser = argparse.ArgumentParser(
        description="Configure un compte administrateur local."
    )
    parser.add_argument("email")
    args = parser.parse_args()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        parser.exit(1, "DATABASE_URL doit être configurée.\n")
    try:
        address = email_address(args.email)
        password = getpass("Mot de passe administrateur : ")
        if password != getpass("Confirmez le mot de passe : "):
            raise ValueError("Les mots de passe ne correspondent pas.")
        bootstrap(Workspace(PostgresOffers(dsn).connect), address, password)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except psycopg.Error:
        parser.exit(
            1,
            "Impossible de configurer le compte dans PostgreSQL. Vérifiez la connexion et les schémas.\n",
        )
    print("Compte administrateur enregistré.")


if __name__ == "__main__":
    main()
