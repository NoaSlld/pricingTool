"""Indicateurs de portefeuille par profil et par fluide."""

from datetime import timedelta
from decimal import Decimal
from statistics import median

import streamlit as st

from domain import FLUIDS, STATUSES, active_grids, family, paris_today, tariff_row
from management_costs import fixed_defaults, line_costs
from market import reference_records
from market_rates import benchmarks
from pricing import GROSS_MARGIN_HELP, annual_bill, complete_prices, gross_pdl
from ui_v2 import euro


def metrics_for_profile(records, market, profile, today, defaults, formulas=None):
    margins, positions = [], []
    kind = "TRVe" if family(profile["fluid"]) == "Électricité" else "PRVG"
    option, dimension, volume, share = (
        profile[key] for key in ("option", "dimension", "volume", "hc_share")
    )
    benchmark = next(
        (
            row
            for ref in market
            if ref["kind"] == kind
            for row in benchmarks(ref)
            if row["option"] == option and row["dimension"] in ("", dimension)
        ),
        None,
    )
    base = (
        annual_bill(
            volume,
            share,
            benchmark["subscription"],
            benchmark["hp"],
            benchmark.get("hc"),
        )[2]
        if benchmark
        else None
    )
    for offer in records:
        if offer["fluid"] != profile["fluid"]:
            continue
        positioned = False
        for grid in active_grids(offer, today):
            row = tariff_row(grid, option, dimension)
            if not positioned and base and complete_prices(row, "ttc"):
                total = annual_bill(
                    volume, share, row["abo_ttc"], row["energy_ttc"], row.get("hc_ttc")
                )[2]
                positions.append((total / base - 1) * 100)
                positioned = True
            if (
                complete_prices(row, "htt")
                and Decimal(volume) > 0
                and (costs := line_costs(grid, row, share, defaults))
            ):
                if family(profile["fluid"]) == "Électricité" and (
                    "fixed_network" not in costs["fixed"]
                    or not {"network", "capacity"} <= set(costs["variable"])
                ):
                    continue
                try:
                    economics = gross_pdl(
                        row, volume, share, costs, grid.get("ttc_policy")
                    )
                except ValueError:
                    continue
                margins.append(
                    (offer["name"], grid["name"], economics["margin"] / Decimal(volume))
                )
    return positions, margins


def dashboard_cards(records, workspace, profiles):
    today = paris_today()
    day = today.isoformat()
    end = (today + timedelta(days=30)).isoformat()
    offers = [item["data"] for item in records]
    active = [(offer, active_grids(offer, day)) for offer in offers]
    active = [(offer, grids) for offer, grids in active if grids]
    a, b, c = st.columns(3)
    active_offers = {
        model: sum(family(offer["fluid"]) == model for offer, _ in active)
        for model in FLUIDS
    }
    commercial_offers = {
        model: sum(
            any(grid["status"] == STATUSES[0] for grid in grids)
            for offer, grids in active
            if family(offer["fluid"]) == model
        )
        for model in FLUIDS
    }
    active_counts = {
        model: sum(
            len(grids) for offer, grids in active if family(offer["fluid"]) == model
        )
        for model in FLUIDS
    }
    commercial_grids = {
        model: sum(
            grid["status"] == STATUSES[0]
            for offer, grids in active
            if family(offer["fluid"]) == model
            for grid in grids
        )
        for model in FLUIDS
    }
    due = {
        model: sum(
            bool(grid["end"] and day <= grid["end"] <= end)
            for offer, grids in active
            if family(offer["fluid"]) == model
            for grid in grids
        )
        for model in FLUIDS
    }

    def breakdown(label, counts):
        return f"{label} · {counts['Gaz']} gaz · {counts['Électricité']} électricité"

    with a, st.container(key="b2c-summary-offers"):
        st.metric("Offres actives", sum(active_offers.values()))
        st.caption(breakdown("Actives", active_offers))
        st.caption(breakdown("Dont en commercialisation", commercial_offers))
    with b, st.container(key="b2c-summary-grids"):
        st.metric("Grilles actives", sum(active_counts.values()))
        st.caption(breakdown("Actives", active_counts))
        st.caption(breakdown("Dont commercialisées", commercial_grids))
    with c, st.container(key="b2c-summary-due"):
        st.metric("Grilles à réviser sous 30 jours", sum(due.values()))
        st.caption(breakdown("Échéances", due))
    market = reference_records(workspace, today)
    for model, column in zip(FLUIDS, st.columns(2)):
        by_id = {
            str(item["id"]): item["data"]
            for item in profiles
            if family(item["data"]["fluid"]) == model
        }
        with column, st.container(border=True):
            st.markdown(f"**{model}** · {'TRVe' if model == 'Électricité' else 'PRVG'}")
            selected = st.selectbox(
                f"Profil {model.lower()}",
                (None, *by_id),
                index=1 if by_id else 0,
                format_func=lambda key, choices=by_id: (
                    choices[key]["name"] if key else "Aucun profil"
                ),
            )
            positions, margins = (
                metrics_for_profile(
                    offers,
                    market,
                    by_id[selected],
                    day,
                    fixed_defaults(workspace, model),
                    next(
                        iter(
                            workspace.list(
                                "gas_ttc" if model == "Gaz" else "electric_ttc"
                            )
                        ),
                        {},
                    )
                    .get("data", {})
                    .get("formulas"),
                )
                if selected
                else ([], [])
            )
            x, y = st.columns(2)
            x.metric(
                "Positionnement médian TTC",
                f"{median(positions):+.1f} %".replace(".", ",") if positions else "—",
            )
            y.metric(
                "Marge brute médiane par grille",
                f"{euro(median(value for _, _, value in margins))}/MWh"
                if margins
                else "—",
                help=GROSS_MARGIN_HELP,
            )
            st.caption(
                f"{len(positions)} offre(s) comparée(s) · {len(margins)} grille(s) avec coûts renseignés"
            )
