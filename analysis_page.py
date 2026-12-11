"""Graphiques de positionnement, cohérence et synthèse B2C."""

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from advanced import coherence
from calendar_events import next_event
from dashboard import dashboard_cards
from domain import (
    MODES,
    PRICE_LABELS,
    STATUSES,
    active_grids,
    family,
    grid_mode,
    paris_today,
    price_fields,
    sorted_grids,
    tariff_row,
    tariff_rows,
)
from pricing import annual_bill, complete_prices
from profitability import (
    PROFILE_MARKS,
    SHADES,
    matrix_filters,
    profitability_page,
    reference_bill,
)
from scenarios import entry_label, grid_entries
from views import price_precision


def heatmap(records):
    entries = {
        key: entry
        for key, entry in grid_entries(records).items()
        if family(entry[0]["data"]["fluid"]) == "Électricité"
    }
    if not entries:
        st.info("Ajoutez une grille d’électricité pour afficher la heatmap.")
        return
    selected = st.multiselect(
        "Grilles",
        list(entries),
        default=list(entries)[:8],
        format_func=lambda key: entry_label(entries[key]),
    )
    options = sorted(
        {row["option"] for key in selected for row in tariff_rows(entries[key][1])}
    )
    if not options:
        return
    a, b = st.columns(2)
    with a:
        option = st.selectbox("Option", options)
    with b:
        fields = price_fields(option)
        field = st.selectbox("Tarif", fields, format_func=PRICE_LABELS.__getitem__)
    data = [
        {
            "Grille": entry_label(entries[key]),
            "Puissance (kVA)": int(row["dimension"]),
            "Prix": float(row[field]),
        }
        for key in selected
        for row in tariff_rows(entries[key][1])
        if row["option"] == option and field in row
    ]
    if not data:
        return
    frame = pd.DataFrame(data)
    chart = (
        alt.Chart(frame)
        .mark_rect(cornerRadius=4)
        .encode(
            x=alt.X("Puissance (kVA):O", sort="ascending"),
            y=alt.Y("Grille:N", axis=alt.Axis(labelLimit=260)),
            color=alt.Color(
                "Prix:Q", title=PRICE_LABELS[field], scale=alt.Scale(scheme="tealblues")
            ),
            tooltip=[
                "Grille:N",
                "Puissance (kVA):O",
                alt.Tooltip(
                    "Prix:Q", format=f".{price_precision(PRICE_LABELS[field])}f"
                ),
            ],
        )
    )
    st.altair_chart(
        chart.properties(height=max(150, min(850, len(selected) * 36))), width="stretch"
    )
    with st.expander("Voir les valeurs"):
        st.dataframe(frame, hide_index=True, width="stretch")


def matrix(records, workspace, profiles=()):
    plot, day, market, selected = matrix_filters(workspace, profiles, "competitive")
    points, missing = [], []
    for slot, profile in selected:
        fluid = family(profile["fluid"])
        kind = "PRVG" if fluid == "Gaz" else "TRVe"
        reference = reference_bill(market, profile, kind)
        if not reference:
            missing.append(f"{profile['name']} · {kind} compatible absent")
            continue
        base, effective = reference
        for record in records:
            offer = record["data"]
            if offer["fluid"] != profile["fluid"]:
                continue
            for grid in active_grids(offer, day.isoformat()):
                row = tariff_row(grid, profile["option"], profile["dimension"])
                if not complete_prices(row, "ttc"):
                    continue
                total = annual_bill(
                    profile["volume"],
                    profile["hc_share"],
                    row["abo_ttc"],
                    row["energy_ttc"],
                    row.get("hc_ttc"),
                )[2]
                points.append(
                    {
                        "Offre": offer["name"],
                        "Grille": grid["name"],
                        "Profil": profile["name"],
                        "Repère": slot,
                        "Fluide et statut": f"{fluid} · {grid['status']}",
                        "Facture annuelle TTC (€)": float(total),
                        "Écart à la référence (€)": float(total - base),
                        "Référence": kind,
                        "Date de référence": effective,
                    }
                )
                break
    with plot:
        if points:
            dots = (
                alt.Chart(alt.InlineData(values=points))
                .mark_point(filled=True, size=115)
                .encode(
                    x=alt.X("Écart à la référence (€):Q"),
                    y=alt.Y("Facture annuelle TTC (€):Q", scale=alt.Scale(zero=False)),
                    color=alt.Color(
                        "Fluide et statut:N",
                        scale=alt.Scale(
                            domain=list(SHADES), range=list(SHADES.values())
                        ),
                        legend=alt.Legend(title=None, orient="bottom"),
                    ),
                    shape=alt.Shape(
                        "Repère:N",
                        scale=alt.Scale(
                            domain=list(PROFILE_MARKS),
                            range=list(PROFILE_MARKS.values()),
                        ),
                        legend=alt.Legend(title=None, orient="bottom"),
                    ),
                    tooltip=[
                        "Offre:N",
                        "Grille:N",
                        "Profil:N",
                        "Référence:N",
                        "Date de référence:N",
                        alt.Tooltip("Écart à la référence (€):Q", format=".2f"),
                        alt.Tooltip("Facture annuelle TTC (€):Q", format=".2f"),
                    ],
                )
            )
            zero = (
                alt.Chart(alt.InlineData(values=[{"Référence TTC": 0}]))
                .mark_rule(color="#9DAEC3", strokeDash=[5, 4])
                .encode(x="Référence TTC:Q")
            )
            references = list(
                {
                    (
                        point["Profil"],
                        point["Repère"],
                        point["Référence"],
                        round(
                            point["Facture annuelle TTC (€)"]
                            - point["Écart à la référence (€)"],
                            8,
                        ),
                    )
                    for point in points
                }
            )
            benchmarks_layer = (
                alt.Chart(
                    alt.InlineData(
                        values=[
                            {
                                "Repère TTC": 0,
                                "Facture annuelle TTC (€)": total,
                                "Profil": profile,
                                "Référence": kind,
                            }
                            for profile, _, kind, total in references
                        ]
                    )
                )
                .mark_point(shape="diamond", size=140, filled=True, color="#F1F5F9")
                .encode(
                    x="Repère TTC:Q",
                    y="Facture annuelle TTC (€):Q",
                    tooltip=["Référence:N", "Profil:N", "Facture annuelle TTC (€):Q"],
                )
            )
            st.altair_chart(
                (dots + zero + benchmarks_layer).properties(height=450), width="stretch"
            )
            st.caption("Le losange indique la facture de référence de chaque profil.")
        else:
            st.info(
                "Aucune offre active avec un tarif TTC et une référence compatibles pour ces profils."
            )
        if missing:
            st.caption("Références manquantes · " + " ; ".join(missing))


def issue_rows(records):
    return [
        {
            "Offre": item["data"]["name"],
            "Grille": name,
            "Option": opt,
            "Palier inférieur": lower,
            "Palier supérieur": higher,
            "Tarif décroissant": PRICE_LABELS[field],
        }
        for item in records
        for name, opt, lower, higher, field in coherence(item["data"])
    ]


def shift_months(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def timeline_segments(records, horizon):
    segments = []
    for record in sorted(
        records,
        key=lambda item: (
            family(item["data"]["fluid"]) != "Gaz",
            item["data"]["name"].casefold(),
            item["data"]["code"],
        ),
    ):
        offer = record["data"]
        grids = {grid["id"]: grid for grid in offer["grids"]}
        names = Counter(
            grid["name"] for grid in grids.values() if grid["status"] in STATUSES[:2]
        )
        for grid in sorted_grids(grids.values()):
            if grid["status"] not in STATUSES[:2]:
                continue
            start = date.fromisoformat(grid["start"])
            end = date.fromisoformat(grid["end"]) if grid["end"] else None
            if grid["status"] == STATUSES[1] and (
                offer.get("renewal_only") or grid.get("renewal_target")
            ):
                periods = [
                    (
                        "Portefeuille",
                        start,
                        end or shift_months(start, offer["months"]),
                        False,
                    )
                ]
            else:
                periods = [
                    (
                        "Commercialisation",
                        start,
                        end or max(horizon, start + timedelta(days=1)),
                        end is None,
                    )
                ]
                if end:
                    periods.append(
                        (
                            "Portefeuille",
                            end,
                            shift_months(end, offer["months"]),
                            False,
                        )
                    )
            label = f"{offer['name']} [{offer['code']}] · {grid['name']}"
            if names[grid["name"]] > 1:
                label += f" · {grid['id'][:8]}"
            for phase, first, last, opened in periods:
                if last <= first:
                    continue
                segments.append(
                    {
                        "Ligne": label,
                        "Offre": offer["name"],
                        "Grille": grid["name"],
                        "Statut": grid["status"],
                        "Début": first.isoformat(),
                        "Fin tracée": last.isoformat(),
                        "Fin": "Non définie" if opened else last.strftime("%d/%m/%Y"),
                        "Période": phase,
                        "Couleur": f"{family(offer['fluid'])} · {phase}",
                    }
                )
    return segments


def grid_timeline(records, today=None):
    today = today or paris_today()
    scale = {
        "3 mois": 3,
        "6 mois": 6,
        "1 an": 12,
        "2 ans": 24,
        "5 ans": 60,
        "Tout": None,
    }
    controls = st.columns((1.1, 1, 1.25, 1.25))
    with controls[0]:
        months = scale[st.selectbox("Échelle de temps", tuple(scale), index=5)]
    with controls[1]:
        centre = (
            st.date_input("Centrer sur", today, format="DD/MM/YYYY")
            if months
            else today
        )
    fluids = controls[2].multiselect(
        "Fluide", ("Gaz", "Électricité"), placeholder="Tous les fluides"
    )
    tariffs = controls[3].multiselect("Tarif", MODES, placeholder="Tous les tarifs")
    visible = [
        {
            "data": {
                **offer,
                "grids": [
                    grid
                    for grid in offer["grids"]
                    if not tariffs or grid_mode(offer, grid) in tariffs
                ],
            }
        }
        for item in records
        for offer in [item["data"]]
        if not fluids or family(offer["fluid"]) in fluids
    ]
    horizon = shift_months(centre, (months + 1) // 2 if months else 6)
    rows = timeline_segments(visible, horizon)
    if not rows:
        st.info("Aucune grille commercialisée ou en portefeuille.")
        return
    if months:
        origin = shift_months(centre, -(months // 2))
    else:
        origin = min(today, *(date.fromisoformat(row["Début"]) for row in rows))
        horizon = max(
            today + timedelta(days=1),
            *(date.fromisoformat(row["Fin tracée"]) for row in rows),
        )
        for row in rows:
            if row["Fin"] == "Non définie":
                row["Fin tracée"] = horizon.isoformat()
    ordered = list(dict.fromkeys(row["Ligne"] for row in rows))
    frame = pd.DataFrame(rows)
    axis = alt.Scale(
        domain=[
            alt.DateTime(year=day.year, month=day.month, date=day.day)
            for day in (origin, horizon)
        ]
    )
    palette = {
        "Gaz · Commercialisation": "#4D9CFF",
        "Gaz · Portefeuille": "#97C9FF",
        "Électricité · Commercialisation": "#F96368",
        "Électricité · Portefeuille": "#FFAAAD",
    }
    bars = (
        alt.Chart(frame)
        .mark_bar(size=10, cornerRadius=2, clip=True)
        .encode(
            x=alt.X(
                "Début:T", scale=axis, title=None, axis=alt.Axis(format="%d/%m/%Y")
            ),
            x2="Fin tracée:T",
            y=alt.Y("Ligne:N", sort=ordered, title=None, axis=alt.Axis(labelLimit=300)),
            color=alt.Color(
                "Couleur:N",
                scale=alt.Scale(domain=list(palette), range=list(palette.values())),
                legend=alt.Legend(title=None, orient="bottom"),
            ),
            tooltip=[
                "Offre:N",
                "Grille:N",
                "Statut:N",
                "Période:N",
                alt.Tooltip("Début:T", format="%d/%m/%Y"),
                "Fin:N",
            ],
        )
    )
    marker = (
        alt.Chart(pd.DataFrame({"Aujourd’hui": [today.isoformat()]}))
        .mark_rule(
            color="#F1F5F9",
            strokeDash=[4, 3],
            strokeWidth=2,
            clip=True,
        )
        .encode(
            x=alt.X("Aujourd’hui:T", scale=axis, title=None),
            tooltip=[alt.Tooltip("Aujourd’hui:T", format="%d/%m/%Y")],
        )
    )
    st.altair_chart(
        (bars + marker).properties(height=max(220, 42 * len(ordered))), width="stretch"
    )
    st.caption(
        "Le repère pointillé indique aujourd’hui. Sans date de fin connue, la commercialisation est tracée jusqu’au bord de la période affichée."
    )


def renewal_nodes(records, source_statuses, target_statuses):
    grids = {
        grid["id"]: (offer, grid)
        for record in records
        for offer in [record["data"]]
        for grid in offer["grids"]
    }
    target_ids = {grid.get("renewal") for _, grid in grids.values()}
    destinations = {
        grid_id: {
            "ID cible": grid_id,
            "Destination": f"{offer['name']} · {grid['name']}",
            "Fluide": family(offer["fluid"]),
            "Statut": grid["status"],
        }
        for grid_id, (offer, grid) in grids.items()
        if grid["status"] in target_statuses
        and (
            offer.get("renewal_only")
            or grid.get("renewal_target")
            or grid_id in target_ids
        )
    }
    origins = []
    for grid_id, (offer, grid) in grids.items():
        if grid["status"] not in source_statuses:
            continue
        target_id = grid.get("renewal")
        if target_id in destinations:
            target_label = destinations[target_id]["Destination"]
        elif target_id in grids:
            target_offer, target = grids[target_id]
            target_label = f"{target_offer['name']} · {target['name']} (masquée)"
        elif target_id:
            target_label = "Grille de renouvellement introuvable"
        else:
            target_label = "Aucun renouvellement renseigné"
        origins.append(
            {
                "ID source": grid_id,
                "ID cible": target_id if target_id in destinations else None,
                "Fluide": family(offer["fluid"]),
                "Origine": f"{offer['name']} · {grid['name']}",
                "Destination": target_label,
                "Statut": grid["status"],
            }
        )
    return (
        sorted(
            origins,
            key=lambda row: (
                row["Fluide"],
                not row["ID cible"],
                row["Destination"].casefold(),
                row["Origine"].casefold(),
                row["ID source"],
            ),
        ),
        sorted(
            destinations.values(),
            key=lambda row: (
                row["Fluide"],
                row["Destination"].casefold(),
                row["ID cible"],
            ),
        ),
    )


RENEWAL_COLORS = {
    ("Gaz", STATUSES[0]): "#4D9CFF",
    ("Gaz", STATUSES[1]): "#97C9FF",
    ("Électricité", STATUSES[0]): "#F96368",
    ("Électricité", STATUSES[1]): "#FFAAAD",
}


def renewal_shade(node):
    return RENEWAL_COLORS.get(
        (node["Fluide"], node["Statut"]),
        "#64748B" if node["Fluide"] == "Gaz" else "#A86B76",
    )


def renewal_chart(sources, targets):
    groups = defaultdict(list)
    origins = []
    for position, source in enumerate(sources):
        left = position * 1.65
        origins.append({**source, "Début": left, "Fin": left + 1, "Centre": left + 0.5})
        if source["ID cible"]:
            groups[source["ID cible"]].append((left, source))

    ribbons, destinations = [], []
    target_cursor = 0.0
    for target in targets:
        target_links = groups[target["ID cible"]]
        size = len(target_links)
        height = max(1, size)
        destinations.append(
            {
                **target,
                "Début": target_cursor,
                "Fin": target_cursor + height,
                "Centre": target_cursor + height / 2,
                "Nombre de grilles": size,
            }
        )
        for offset, (left, link) in enumerate(target_links):
            right = target_cursor + offset
            for step in range(25):
                fraction = step / 24
                weight = fraction**2 * (3 - 2 * fraction)
                lower = left + (right - left) * weight
                ribbons.append(
                    {
                        **link,
                        "X": 0.35 + 0.30 * fraction,
                        "Début": lower,
                        "Fin": lower + 1,
                    }
                )
        target_cursor += height + 0.65

    x = alt.Scale(domain=[0, 1])
    y = alt.Scale(domain=[0, max(len(sources) * 1.65, target_cursor, 1)], reverse=True)
    colors = alt.Color("Teinte:N", scale=None, legend=None)
    tooltip = ["Origine:N", "Destination:N", "Fluide:N", "Statut:N"]
    paths = (
        alt.Chart(
            alt.InlineData(
                values=[{**node, "Teinte": renewal_shade(node)} for node in ribbons]
            )
        )
        .mark_area(opacity=0.44)
        .encode(
            x=alt.X("X:Q", scale=x, axis=None),
            y=alt.Y("Début:Q", scale=y, axis=None, stack=None),
            y2="Fin:Q",
            color=colors,
            detail="ID source:N",
            tooltip=tooltip,
        )
    )

    def nodes(rows, left, right, field, align, hints):
        frame = alt.Chart(
            alt.InlineData(
                values=[{**node, "Teinte": renewal_shade(node)} for node in rows]
            )
        )
        bars = frame.mark_rect(cornerRadius=2).encode(
            x=alt.XDatum(left, scale=x, axis=None),
            x2=alt.X2Datum(right),
            y=alt.Y("Début:Q", scale=y, axis=None),
            y2="Fin:Q",
            color=colors,
            tooltip=hints,
        )
        labels = frame.mark_text(
            align=align,
            dx=-6 if align == "right" else 6,
            limit=235,
            fontSize=12,
            color="#FFFFFF",
        ).encode(
            x=alt.XDatum(left if align == "right" else right, scale=x, axis=None),
            y=alt.Y("Centre:Q", scale=y, axis=None),
            text=f"{field}:N",
            tooltip=hints,
        )
        return bars + labels

    layers = []
    if ribbons:
        layers.append(paths)
    if origins:
        layers.append(nodes(origins, 0.337, 0.35, "Origine", "right", tooltip))
    if destinations:
        layers.append(
            nodes(
                destinations,
                0.65,
                0.663,
                "Destination",
                "left",
                ["Destination:N", "Nombre de grilles:Q", "Fluide:N", "Statut:N"],
            )
        )
    return alt.layer(*layers).properties(
        height=max(205, 40 * max(len(sources), len(targets)))
    )


def renewals_page(records):
    origin, target = st.columns(2)
    source_statuses = origin.multiselect(
        "Statuts des grilles d’origine",
        STATUSES,
        default=STATUSES[:2],
    )
    target_statuses = target.multiselect(
        "Statuts des grilles de renouvellement",
        STATUSES,
        default=STATUSES,
    )
    sources, targets = renewal_nodes(records, source_statuses, target_statuses)
    if not sources and not targets:
        st.info("Aucune grille ne correspond aux statuts sélectionnés.")
        return
    left, right = st.columns(2)
    left.markdown("**Grilles d’origine**")
    right.markdown("**Grilles de renouvellement**")
    st.altair_chart(renewal_chart(sources, targets), width="stretch")
    st.caption(
        "Les grilles sans rattachement restent affichées. Chaque ruban représente un rattachement enregistré."
    )


def analyses_page(records, workspace, comparator, profiles=()):
    records = sorted(
        records,
        key=lambda record: (
            family(record["data"]["fluid"]) != "Gaz",
            record["data"]["name"].casefold(),
        ),
    )
    section = st.segmented_control(
        "Analyses",
        (
            "Frise des grilles",
            "Renouvellements",
            "Matrice de rentabilité brute",
            "Matrice concurrentielle",
            "Heatmap",
            "Comparaison des offres",
            "Cohérence",
        ),
        default="Frise des grilles",
        label_visibility="collapsed",
    )
    if section == "Frise des grilles":
        grid_timeline(records)
    elif section == "Renouvellements":
        renewals_page(records)
    elif section == "Matrice de rentabilité brute":
        profitability_page(records, workspace, profiles)
    elif section == "Heatmap":
        heatmap(records)
    elif section == "Comparaison des offres":
        comparator(records)
    elif section == "Cohérence":
        st.caption(
            "Signalement des baisses d’abonnement en montant de puissance. En gaz, contrôle de la progression de l’abonnement et du kWh par zone."
        )
        issues = issue_rows(records)
        if issues:
            st.dataframe(issues, hide_index=True, width="stretch")
        else:
            st.success("Aucune incohérence détectée par les règles de palier.")
    else:
        matrix(records, workspace, profiles)


def executive(records, workspace, profiles=()):
    dashboard_cards(records, workspace, profiles)
    issues = issue_rows(records)
    today = paris_today()
    calendar = [
        event
        for item in workspace.list("calendar")
        if (event := next_event(item["data"], today)) is not None
    ]
    columns = st.columns(2)
    columns[0].metric("Contrôles tarifaires à examiner", len(issues), border=True)
    columns[1].metric("Évolutions réglementaires à venir", len(calendar), border=True)
    if issues:
        with st.expander("Consulter les incohérences"):
            st.dataframe(issues, hide_index=True, width="stretch")
    st.subheader("Prochaine échéance réglementaire")
    if not calendar:
        st.caption("Aucune échéance à venir dans le calendrier.")
        return
    next_date = min(row["date"] for row in calendar)
    effective = date.fromisoformat(next_date)
    remaining = (effective - today).days
    countdown = (
        "Aujourd’hui"
        if remaining == 0
        else "Demain"
        if remaining == 1
        else f"Dans {remaining} jours"
    )
    st.metric(effective.strftime("%d/%m/%Y"), countdown, border=True)
    st.dataframe(
        [
            {
                "Échéance": row["name"],
                "Périmètre": row["scope"],
                "Source": row["source"],
            }
            for row in sorted(calendar, key=lambda row: row["name"].casefold())
            if row["date"] == next_date
        ],
        hide_index=True,
        width="stretch",
        column_config={"Source": st.column_config.LinkColumn("Source")},
    )
