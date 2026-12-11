"""Référentiels datés, calendrier et portefeuille déclaratif."""

from datetime import date
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

from calendar_events import annual_events, next_event, offer_end_events
from domain import CLIENTS, DIMENSIONS, decimal_value, identifier, paris_today
from market_rates import benchmarks, parse_rate_rows, rate_rows, reference_grid
from pricing import bounded_decimal
from shared_costs import (
    COSTS,
    GAS_NETWORK,
    gas_network_settings,
    shared_settings,
    shared_snapshot,
    variable_market_settings,
)
from tax_schedules import CTA_FIELDS, FTAS, TURPE_CTA, calculated_cta
from ui_v2 import export_menu
from views import formatted_price, price_precision, tariff_column_config

TRVE_SOURCE = "https://www.cre.fr/documents/deliberations/tarifs-reglementes-de-vente-delectricite-en-france-metropolitaine-continentale-et-en-zones-non-interconnectees.html"

PRVG_SOURCE = "https://www.cre.fr/consommateurs/prix-reperes-et-references/prix-repere-de-vente-de-gaz-naturel-a-destination-des-clients-residentiels.html"


def french_date(value):
    return date.fromisoformat(value).strftime("%d/%m/%Y")


REFERENCES = ("TRVe", "PRVG")
UNITS = ("€/MWh", "€/kWh", "€/an", "%")
PORTFOLIO_FIELDS = {
    "contracts": "Contrats actifs",
    "volume": "Consommation (MWh)",
    "churn": "Contrats résiliés",
}


def numeric(value, label, minimum=0, maximum=1_000_000_000_000):
    return format(bounded_decimal(value, label, minimum, maximum), "f")


def record_editor(records, label, formatter):
    entries = {item["id"]: item for item in records}
    selected = st.selectbox(
        label,
        (None, *entries),
        format_func=lambda key: (
            "Nouvelle entrée" if key is None else formatter(entries[key]["data"])
        ),
    )
    return entries.get(selected)


def store_entry(workspace, kind, record, data):
    workspace.put(
        kind,
        record["id"] if record else identifier(),
        data,
        record["revision"] if record else None,
    )


def reference_records(workspace, as_of):
    return workspace.effective_references(as_of.isoformat())


def selected_benchmark(references, kind, prefix):
    available = [ref for ref in references if ref["kind"] == kind]
    if not available:
        return None
    index = st.selectbox(
        f"Référence {kind}",
        range(len(available)),
        format_func=lambda key: f"{available[key]['date']} · {available[key]['name']}",
        key=f"{prefix}-{kind}-reference",
    )
    rows = benchmarks(available[index])
    if len(rows) == 1:
        return rows[0]
    option = st.selectbox(
        f"Option {kind}",
        list(dict.fromkeys(row["option"] for row in rows)),
        key=f"{prefix}-{kind}-option",
    )
    eligible = [row for row in rows if row["option"] == option]
    if len(eligible) == 1:
        return eligible[0]
    dimension = st.selectbox(
        f"Puissance {kind} (kVA)",
        [row["dimension"] for row in eligible],
        key=f"{prefix}-{kind}-dimension",
    )
    return next(row for row in eligible if row["dimension"] == dimension)


def source_valid(name, source, optional=False):
    if not name.strip():
        raise ValueError("Renseignez l’intitulé.")
    if (source.strip() or not optional) and not source.strip().startswith(
        ("https://", "http://")
    ):
        raise ValueError("Renseignez un lien de source HTTP ou HTTPS.")


def entry_header(record, initial, optional_source=False):
    a, b = st.columns((2, 1))
    with a:
        name = st.text_input("Intitulé", initial.get("name", ""), max_chars=160)
    with b:
        effective = st.date_input(
            "Date d’effet",
            date.fromisoformat(initial["date"]) if record else paris_today(),
            format="DD/MM/YYYY",
        )
    source = st.text_input(
        "Lien de la source (facultatif)" if optional_source else "Lien de la source",
        initial.get("source", ""),
    )
    return name, effective, source


def editor_rates(kind, initial, form_key):
    previous = rate_rows(initial) if initial else []
    tables = {}
    groups = reference_grid(kind)
    panels = st.tabs(list(groups)) if len(groups) > 1 else (st.container(),)
    if kind == "PRVG":
        st.caption(
            "Saisissez les abonnements et les prix moyens TTC. Le HT et les bornes basse et haute sont facultatifs."
        )
    else:
        st.caption(
            "Les prix TRVe acceptent jusqu’à cinq décimales. Les cellules sans donnée restent vides."
        )
        if initial and "rows" not in initial and not initial.get("dimension"):
            st.caption(
                "Cette référence historique n’était pas liée à une puissance. Reportez ses tarifs sur les puissances concernées si vous souhaitez l’actualiser."
            )
    for panel, (option, (dimensions, labels)) in zip(panels, groups.items()):
        with panel:
            rows = []
            for dimension in dimensions:
                existing = next(
                    (
                        row
                        for row in previous
                        if (
                            row["option"] == dimension
                            if kind == "PRVG"
                            else (row["option"], row.get("dimension"))
                            == (option, dimension)
                        )
                    ),
                    {},
                )
                rows.append(
                    {
                        "dimension": dimension,
                        **{field: existing.get(field, "") for field in labels},
                    }
                )
            tables[option] = st.data_editor(
                pd.DataFrame(rows),
                key=f"rates-{form_key}-{option}",
                disabled=["dimension"],
                hide_index=True,
                width="stretch",
                height="content",
                column_config={
                    "dimension": "Puissance (kVA)" if kind == "TRVe" else "Option",
                    **{
                        field: st.column_config.TextColumn(label)
                        for field, label in labels.items()
                    },
                },
            )
    return tables


def two_month_calendar(rows, offers):
    names = (
        "Janvier",
        "Février",
        "Mars",
        "Avril",
        "Mai",
        "Juin",
        "Juillet",
        "Août",
        "Septembre",
        "Octobre",
        "Novembre",
        "Décembre",
    )
    today = paris_today()
    month_picker = st.columns((5, 1), vertical_alignment="center")
    with (
        month_picker[1],
        st.popover(
            "", icon=":material/calendar_month:", help="Changer le premier mois affiché"
        ),
    ):
        chosen = st.date_input(
            "Premier mois affiché",
            today.replace(day=1),
            format="DD/MM/YYYY",
            max_value=date(9998, 11, 30),
        )
    start = chosen.replace(day=1)
    next_year, next_month = divmod(start.year * 12 + start.month, 12)
    following = date(next_year, next_month + 1, 1)
    months = (start, following)
    month_labels = [f"{names[day.month - 1]} {day.year}" for day in months]
    events = sorted(
        (
            item
            for year in sorted({day.year for day in months})
            for item in annual_events([*rows, *offer_end_events(offers)], year)
            if date.fromisoformat(item["date"]).replace(day=1) in months
        ),
        key=lambda row: row["date"],
    )
    month_picker[0].markdown(f"**{month_labels[0]} · {month_labels[1]}**")
    if not events:
        st.caption("Aucune échéance pour ces deux mois.")
        return
    points = []
    slots = {}
    for item in events:
        day = date.fromisoformat(item["date"])
        slots[day] = slots.get(day, 0) + 1
        points.append(
            {
                "Mois": f"{names[day.month - 1]} {day.year}",
                "Jour": day.day,
                "Type": item["type"],
                "Échéance": item["name"],
                "Date": day.strftime("%d/%m/%Y"),
                "Point": slots[day],
            }
        )
    st.altair_chart(
        alt.Chart(pd.DataFrame(points))
        .mark_circle(size=115)
        .encode(
            x=alt.X(
                "Jour:Q",
                scale=alt.Scale(domain=[0.5, 31.5]),
                axis=alt.Axis(tickMinStep=1),
            ),
            y=alt.Y("Mois:N", sort=month_labels, title=None),
            color=alt.Color(
                "Type:N",
                scale=alt.Scale(
                    domain=["Fin d’offre", "Événement réglementaire"],
                    range=["#f5ac68", "#55dfbe"],
                ),
            ),
            yOffset=alt.YOffset(
                "Point:O",
                scale=alt.Scale(domain=list(range(1, max(slots.values()) + 1))),
            ),
            tooltip=["Date:N", "Type:N", "Échéance:N"],
        )
        .properties(height=max(300, 44 * max(slots.values()))),
        width="stretch",
    )


def calendar_page(workspace, persist, offers):
    records = workspace.list("calendar")
    rows = sorted((item["data"] for item in records), key=lambda row: row["date"])
    two_month_calendar(rows, offers)
    with st.popover(
        "Ajouter ou modifier un événement", icon=":material/add:", type="primary"
    ):
        record = record_editor(
            records, "Événement", lambda row: f"{row['date']} · {row['name']}"
        )
        initial = record["data"] if record else {}
        key = f"calendar-{record['id'] if record else 'new'}-{record['revision'] if record else 0}"
        recurrence = initial.get("recurrence") or {}
        repeats = st.checkbox(
            "Événement récurrent", value=bool(recurrence), key=f"{key}-repeat"
        )
        with st.form(key, border=False):
            a, b, c = st.columns((2, 1, 1))
            with a:
                name = st.text_input("Intitulé", initial.get("name", ""), max_chars=160)
            with b:
                effective = st.date_input(
                    "Date d’effet",
                    date.fromisoformat(initial["date"]) if record else paris_today(),
                    format="DD/MM/YYYY",
                )
            with c:
                scope = st.text_input(
                    "Périmètre (facultatif)", initial.get("scope", ""), max_chars=120
                )
            if repeats:
                a, b = st.columns(2)
                with a:
                    interval = st.number_input(
                        "Tous les", 1, 100, recurrence.get("interval", 1)
                    )
                with b:
                    units = ("semaine", "mois", "année")
                    unit = st.selectbox(
                        "Période",
                        units,
                        index=units.index(recurrence.get("unit", "mois")),
                    )
            a, b = st.columns(2)
            with a:
                source = st.text_input(
                    "Lien de la source (facultatif)", initial.get("source", "")
                )
            with b:
                detail = st.text_input(
                    "Notes (facultatif)", initial.get("detail", ""), max_chars=2000
                )
            if st.form_submit_button("Enregistrer l’événement", type="primary"):

                def save():
                    source_valid(name, source, optional=True)
                    store_entry(
                        workspace,
                        "calendar",
                        record,
                        {
                            "name": name.strip(),
                            "date": effective.isoformat(),
                            "scope": scope.strip(),
                            "source": source.strip(),
                            "detail": detail,
                            "recurrence": {"interval": interval, "unit": unit}
                            if repeats
                            else None,
                        },
                    )

                persist(save)
    if rows:
        st.dataframe(
            [
                {
                    "Date d’effet": french_date(row["date"]),
                    "Prochaine occurrence": french_date(upcoming["date"])
                    if (upcoming := next_event(row, paris_today()))
                    else "—",
                    "Récurrence": f"{row['recurrence']['interval']} × {row['recurrence']['unit']}"
                    if row.get("recurrence")
                    else "—",
                    "Évolution": row["name"],
                    "Périmètre": row["scope"],
                    "Source": row["source"],
                    "Notes": row["detail"],
                }
                for row in rows
            ],
            hide_index=True,
            width="stretch",
            column_config={"Source": st.column_config.LinkColumn("Source")},
        )


COMPONENT_PANELS = {
    "Électricité": {
        "TRVe": "TRVe",
        "CEE": "cee",
        "RE": "re",
        "GO": "origin",
        "Sourcing": "sourcing",
        "TURPE": "TURPE",
        "CTA": "CTA électricité",
        "TVA": "TVA électricité",
        "Accise": "Accise électricité",
        "Garantie de capacité": "Capacité",
    },
    "Gaz": {
        "PRVG": "PRVG",
        "Sourcing": "sourcing",
        "CEE": "cee",
        "CE": "ce",
        "CPB": "cpb",
        "GO": "origin",
        "ATRT": "ATRT",
        "ATRD": "ATRD",
        "CTA": "CTA gaz",
        "TVA": "TVA gaz",
        "Accise": "Accise gaz",
    },
}


def market_page(workspace, persist, offers=()):
    fluid = (
        st.segmented_control(
            "Fluide",
            ("Électricité", "Gaz", "Calendrier réglementaire"),
            default="Électricité",
            label_visibility="collapsed",
        )
        or "Électricité"
    )
    if fluid == "Calendrier réglementaire":
        calendar_page(workspace, persist, offers)
        return
    panels = COMPONENT_PANELS[fluid]
    label = st.segmented_control(
        "Référentiels",
        tuple(panels),
        default=next(iter(panels)),
        key=f"reference-panel-{fluid}",
        label_visibility="collapsed",
    ) or next(iter(panels))
    kind = panels[label]
    if kind in ("TRVe", "PRVG"):
        benchmark_page(workspace, persist, kind)
    else:
        component_page(workspace, persist, fluid, kind, label)


def close_market_editor():
    st.session_state.pop("market-component-editor", None)
    close_history_action()


@st.dialog("Saisir une valeur de marché", width="large", on_dismiss=close_market_editor)
def market_component_editor(workspace, persist, fluid, kind, label, record=None):
    st.subheader(label)

    def save_and_close(operation):
        def save():
            operation()
            close_market_editor()

        persist(save)

    if kind in COSTS:
        shared_settings(workspace, save_and_close, kind, record)
    elif kind in GAS_NETWORK:
        gas_network_settings(workspace, save_and_close, kind, record)
    else:
        variable_market_settings(workspace, save_and_close, fluid, kind, label, record)


def component_page(workspace, persist, fluid, kind, label):
    identity = (fluid, kind)
    add, export, _ = st.columns((1.5, 1, 5))
    with add:
        st.button(
            f"Ajouter · {label}",
            type="primary",
            icon=":material/add:",
            on_click=lambda: st.session_state.update(
                {"market-component-editor": identity}
            ),
        )
    if st.session_state.get("market-component-editor") == identity:
        market_component_editor(workspace, persist, fluid, kind, label)
    shared_fields = COSTS.get(kind) or GAS_NETWORK.get(kind)
    group = "shared_cost" if shared_fields else "market_costs"
    fields = shared_fields or {kind: f"{label} (€/MWh)"}
    if kind == "TURPE":
        fields = {**fields, **TURPE_CTA, "cta_rate": "Ancien taux CTA (%)"}

    def concerned(item):
        data = item["data"]
        if shared_fields:
            return data["kind"] == kind
        return data["fluid"] == fluid and kind in data["values"]

    records = [item for item in workspace.list(group) if concerned(item)]
    rows = component_rows((item["data"] for item in records), fields)
    with export:
        export_menu(
            [
                {
                    "Date d’effet": french_date(day),
                    **({"Palier": dimension} if dimension else {}),
                    "Tarif": fields[field],
                    "Valeur": float(value),
                }
                for day, dimension, field, value in sorted(rows)
            ],
            f"{'gaz' if fluid == 'Gaz' else 'electricite'}-{kind.casefold().replace(' ', '-')}",
            label,
        )
    if kind in CTA_FIELDS:
        entries = workspace.list("shared_cost")
        day = st.date_input(
            "Barème CTA au", paris_today(), format="DD/MM/YYYY", key=f"cta-day-{fluid}"
        )
        snapshot = shared_snapshot(entries, fluid, day.isoformat(), {})
        table = []
        if kind in snapshot:
            gas = fluid == "Gaz"
            for dimension in ("T1", "T2") if gas else DIMENSIONS["Base"]:
                line = {"Catégorie" if gas else "Puissance (kVA)": dimension}
                for fta in ("CTA (€/an)",) if gas else FTAS:
                    try:
                        value = calculated_cta(
                            snapshot, dimension if gas else "Base", dimension, fta
                        )
                        line[fta] = formatted_price(value, "CTA (€/an)")
                    except ValueError:
                        line[fta] = "—"
                table.append(line)
            st.dataframe(table, hide_index=True)
            if not gas and any(row[fta] == "—" for row in table for fta in FTAS):
                st.caption(
                    "Complétez les sources CTA dans le barème TURPE applicable à cette date."
                )
    component_trend(fluid, kind, label, rows, fields)
    event, record, action = history_selection(
        [item for item in workspace.history(group) if concerned(item)],
        records,
        f"{fluid}-{kind}",
    )
    if event:
        st.dataframe(
            [
                {
                    "Palier": dimension or "—",
                    "Tarif": fields[field],
                    "Valeur": formatted_price(value, fields[field]),
                }
                for _, dimension, field, value in component_rows(
                    (event["data"],), fields
                )
            ],
            hide_index=True,
            width="stretch",
        )
    if action == "edit":
        market_component_editor(workspace, persist, fluid, kind, label, record)
    elif action == "delete":
        remove_reference(
            workspace, persist, group, record, kind if not shared_fields else None
        )


def component_rows(entries, fields):
    return [
        (entry["date"], dimension, field, value)
        for entry in entries
        for dimension, values in (
            list(entry["rows"].items()) if "rows" in entry else [("", entry["values"])]
        )
        + (
            [("Toutes puissances", {"cta_rate": entry["cta_rate"]})]
            if "cta_rate" in entry
            else []
        )
        + ([("Sources CTA", entry["cta_sources"])] if entry.get("cta_sources") else [])
        for field, value in values.items()
        if field in fields
    ]


def component_trend(fluid, kind, label, rows, fields):
    st.subheader(f"Évolution · {label}")
    if not rows:
        st.caption("Aucune valeur enregistrée.")
        return
    key = f"component-{fluid}-{kind}"
    dimension = ""
    if any(row[1] for row in rows):
        dimensions = sorted(
            {row[1] for row in rows},
            key=lambda value: (
                not value.isdecimal(),
                int(value) if value.isdecimal() else value,
            ),
        )
        dimension = st.selectbox(
            "Puissance (kVA)" if kind == "TURPE" else "Catégorie / zone",
            dimensions,
            key=f"{key}-dimension",
        )
    rows = [row for row in rows if row[1] == dimension]
    available = [field for field in fields if any(row[2] == field for row in rows)]
    field = (
        st.selectbox(
            "Tarif suivi",
            available,
            format_func=fields.__getitem__,
            key=f"{key}-field-{dimension}",
        )
        if len(available) > 1
        else available[0]
    )
    frame = pd.DataFrame(
        [
            {"Date d’effet": pd.Timestamp(day), "Prix": float(value)}
            for day, _, component, value in sorted(rows)
            if component == field
        ]
    )
    trend_view(frame, fields[field], key)


def trend_view(frame, unit, key):
    view = st.segmented_control(
        "Vue", ("Graphique", "Tableau"), default="Graphique", key=f"trend-view-{key}"
    )
    if view == "Tableau":
        st.dataframe(
            frame.assign(
                **{"Date d’effet": frame["Date d’effet"].dt.strftime("%d/%m/%Y")}
            ).rename(columns={"Prix": unit}),
            column_config=tariff_column_config([unit]),
            hide_index=True,
            width="stretch",
        )
        return
    st.altair_chart(
        alt.Chart(frame)
        .mark_line(point=True)
        .encode(
            x=alt.X("Date d’effet:T", axis=alt.Axis(format="%d/%m/%Y")),
            y=alt.Y(
                "Prix:Q",
                title=unit,
                scale=alt.Scale(zero=False),
                axis=alt.Axis(format=f".{price_precision(unit) or 0}f"),
            ),
            tooltip=[
                alt.Tooltip("Date d’effet:T", format="%d/%m/%Y"),
                alt.Tooltip(
                    "Prix:Q",
                    title=unit,
                    format=f".{price_precision(unit) if price_precision(unit) is not None else 2}f",
                ),
            ],
        )
        .properties(height=280),
        width="stretch",
    )


def benchmark_page(workspace, persist, kind):
    records = [
        item for item in workspace.list("reference") if item["data"]["kind"] == kind
    ]
    default_source = {"TRVe": TRVE_SOURCE, "PRVG": PRVG_SOURCE}[kind]
    add, export, _, source = st.columns((1.3, 1, 4, 1.8))
    with add, st.popover(f"Ajouter · {kind}", icon=":material/add:", type="primary"):
        day = st.date_input(
            "Date d’effet", paris_today(), format="DD/MM/YYYY", key=f"new-date-{kind}"
        )
        reference_form(
            workspace,
            persist,
            kind,
            True,
            None,
            {},
            f"reference-{kind}-new-0",
            (kind, day, default_source),
        )
    with export:
        export_menu(benchmark_exports(kind, records), kind.lower(), kind)
    with source:
        st.link_button(
            "Voir la source",
            default_source,
            icon=":material/open_in_new:",
            width="stretch",
        )
    reference_trend(kind, records)
    reference_history(workspace, kind, records, persist, default_source)


def benchmark_exports(kind, records):
    groups = reference_grid(kind)
    return [
        {
            "Date d’effet": french_date(item["data"]["date"]),
            "Option": row["option"],
            **(
                {"Puissance (kVA) / Zone": row.get("dimension")}
                if kind == "TRVe"
                else {}
            ),
            **{
                title: float(row[field])
                for field, title in groups["PRVG" if kind == "PRVG" else row["option"]][
                    1
                ].items()
                if field in row
            },
            "Source": item["data"].get("source"),
        }
        for item in sorted(records, key=lambda item: item["data"]["date"], reverse=True)
        for row in rate_rows(item["data"])
    ]


def close_history_action():
    st.session_state.pop("market-history-action", None)


def persist_history_action(persist, operation):
    def save():
        operation()
        close_history_action()

    persist(save)


@st.dialog("Modifier la référence", width="large", on_dismiss=close_history_action)
def edit_benchmark(workspace, persist, kind, record, source):
    initial = record["data"]
    day = st.date_input(
        "Date d’effet",
        date.fromisoformat(initial["date"]),
        format="DD/MM/YYYY",
        key=f"edit-date-{record['id']}",
    )
    header = (initial["name"], day, initial.get("source") or source)
    form_key = f"reference-{kind}-{record['id']}-{record['revision']}"
    reference_form(
        workspace,
        lambda operation: persist_history_action(persist, operation),
        kind,
        True,
        record,
        initial,
        form_key,
        header,
    )


@st.dialog("Supprimer la saisie", on_dismiss=close_history_action)
def remove_reference(workspace, persist, group, record, field=None):
    initial = record["data"]
    st.write(f"Supprimer la saisie du {french_date(initial['date'])} ?")
    if st.button(
        "Confirmer la suppression",
        key=f"reference-delete-{record['id']}",
        type="primary",
    ):
        data = {**initial, "deleted": True}
        if field:
            remaining = {
                key: value for key, value in initial["values"].items() if key != field
            }
            if remaining:
                data = {**initial, "values": remaining}
        persist_history_action(
            persist, lambda: store_entry(workspace, group, record, data)
        )


def generic_trend(kind, records):
    st.subheader(f"Évolution · {kind}")
    if not records:
        st.caption("Enregistrez une valeur pour afficher son évolution.")
        return
    entries = [item["data"] for item in records]
    units = sorted({entry["unit"] for entry in entries})
    unit = st.selectbox("Unité suivie", units, key=f"trend-unit-{kind}")
    names = sorted({entry["name"] for entry in entries if entry["unit"] == unit})
    name = st.selectbox("Série suivie", names, key=f"trend-name-{kind}")
    data = [
        {"Date d’effet": pd.Timestamp(entry["date"]), "Valeur": float(entry["value"])}
        for entry in entries
        if (entry["name"], entry["unit"]) == (name, unit)
    ]
    st.altair_chart(
        alt.Chart(pd.DataFrame(data))
        .mark_line(point=True)
        .encode(
            x=alt.X("Date d’effet:T", axis=alt.Axis(format="%d/%m/%Y")),
            y=alt.Y("Valeur:Q", title=unit, scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("Date d’effet:T", format="%d/%m/%Y"),
                alt.Tooltip("Valeur:Q", title=unit),
            ],
        )
        .properties(height=280),
        width="stretch",
    )


def reference_form(
    workspace, persist, kind, benchmark, record, initial, form_key, header
):
    with st.form(form_key, border=False):
        name, effective, source = header if header else entry_header(record, initial)
        if benchmark:
            tables = editor_rates(kind, initial, form_key)
        else:
            a, b = st.columns(2)
            with a:
                value = st.text_input("Valeur", initial.get("value", ""))
            with b:
                unit = st.selectbox(
                    "Unité", UNITS, index=UNITS.index(initial.get("unit", UNITS[0]))
                )
        if st.form_submit_button("Enregistrer la valeur", type="primary"):

            def save():
                source_valid(name, source, optional=kind == "TRVe")
                entry = {
                    "name": name.strip(),
                    "date": effective.isoformat(),
                    "source": source.strip(),
                    "kind": kind,
                }
                if benchmark:
                    entry["rows"] = parse_rate_rows(
                        kind,
                        {
                            option: table.to_dict("records")
                            for option, table in tables.items()
                        },
                    )
                else:
                    entry.update(value=numeric(value, "Valeur"), unit=unit)
                store_entry(workspace, "reference", record, entry)

            persist(save)


def reference_history(workspace, kind, records, persist, source):
    events = [
        entry
        for entry in workspace.history("reference")
        if entry["data"]["kind"] == kind
    ]
    event, record, action = history_selection(events, records, kind)
    if event:
        show_reference(kind, event["data"])
    if action == "edit":
        edit_benchmark(workspace, persist, kind, record, source)
    elif action == "delete":
        remove_reference(workspace, persist, "reference", record)


def history_selection(events, records, key):
    st.subheader("Historique des saisies")
    if not events:
        st.caption("Aucune saisie enregistrée.")
        return None, None, None

    def label(index):
        entry = events[index]
        entered = (
            entry["recorded_at"]
            .astimezone(ZoneInfo("Europe/Paris"))
            .strftime("%d/%m/%Y à %H:%M")
        )
        return (
            f"{entered} · effet {french_date(entry['data']['date'])} · révision {entry['revision']}"
            + (" · supprimée" if entry["data"].get("deleted") else "")
        )

    selector, edit, delete = st.columns((5, 1, 1), vertical_alignment="bottom")
    selected = selector.selectbox(
        "Saisie à consulter",
        range(len(events)),
        format_func=label,
        key=f"reference-history-{key}",
    )
    event = events[selected]
    record = next(
        (
            item
            for item in records
            if (item["id"], item["revision"]) == (event["id"], event["revision"])
        ),
        None,
    )
    identity = (key, event["id"], event["revision"])
    for column, action, label, icon in (
        (edit, "edit", "Modifier", "edit"),
        (delete, "delete", "Supprimer", "delete"),
    ):
        column.button(
            label,
            icon=f":material/{icon}:",
            disabled=not record,
            key=f"history-{action}-{key}",
            on_click=st.session_state.update,
            args=({"market-history-action": (*identity, action)},),
        )
    selected_action = st.session_state.get("market-history-action")
    return (
        event,
        record,
        (
            selected_action[-1]
            if record and selected_action and selected_action[:3] == identity
            else None
        ),
    )


def show_reference(kind, snapshot):
    if snapshot.get("import_file"):
        st.caption(f"Données importées de {snapshot['import_file']}")
    saved_rows = rate_rows(snapshot)
    for option, (_, fields) in reference_grid(kind).items():
        visible = [
            row for row in saved_rows if kind == "PRVG" or row["option"] == option
        ]
        if not visible:
            continue
        if kind == "TRVe":
            st.markdown(f"**{option}**")
        labels = {"option": "Option", "dimension": "Puissance (kVA)", **fields}
        frame = pd.DataFrame(visible)
        for field in fields:
            if field in frame:
                frame[field] = pd.to_numeric(frame[field], errors="coerce")
        st.dataframe(
            frame[[field for field in labels if field in frame]].rename(columns=labels),
            column_config=tariff_column_config(fields.values()),
            hide_index=True,
            width="stretch",
        )


def reference_trend(kind, records):
    st.subheader(f"Évolution du {kind}")
    if not records:
        st.caption("Enregistrez une référence pour afficher son évolution.")
        return
    entries = {}
    for item in sorted(records, key=lambda item: (item["revision"], item["id"])):
        for row in rate_rows(item["data"]):
            entries[
                (
                    item["data"]["date"],
                    row["option"],
                    row.get("dimension", "") if kind == "TRVe" else "",
                )
            ] = row
    a, b, c = st.columns(3)
    with a:
        option = st.selectbox(
            "Option suivie",
            sorted({key[1] for key in entries}),
            key=f"trend-option-{kind}",
        )
    dimensions = sorted(
        {key[2] for key in entries if key[1] == option},
        key=lambda value: (
            not value.isdecimal(),
            int(value) if value.isdecimal() else value,
        ),
    )
    with b:
        dimension = (
            st.selectbox(
                "Puissance suivie (kVA)",
                dimensions,
                format_func=lambda value: value or "Non précisée",
                key=f"trend-power-{kind}",
            )
            if kind == "TRVe"
            else ""
        )
    fields = reference_grid(kind)["PRVG" if kind == "PRVG" else option][1]
    observed = [
        (day, row)
        for (day, opt, dim), row in entries.items()
        if (opt, dim) == (option, dimension)
    ]
    available = [field for field in fields if any(field in row for _, row in observed)]
    if not available:
        return
    default = "avg_ttc" if kind == "PRVG" else "energy_ttc"
    with c:
        field = st.selectbox(
            "Tarif suivi",
            available,
            index=available.index(default) if default in available else 0,
            format_func=fields.__getitem__,
            key=f"trend-field-{kind}",
        )
    frame = pd.DataFrame(
        [
            {"Date d’effet": pd.Timestamp(day), "Prix": float(row[field])}
            for day, row in sorted(observed)
            if field in row
        ]
    )
    trend_view(frame, fields[field], kind)


def portfolio_page(workspace, offers, persist):
    records = workspace.list("portfolio")
    active_offers = {item["data"]["code"]: item["data"] for item in offers}
    rows = [item["data"] for item in records]
    if rows:
        a, b, c = st.columns(3)
        with a:
            selected_fluid = st.multiselect(
                "Fluides", sorted({row["fluid"] for row in rows})
            )
        with b:
            selected_client = st.multiselect("Clientèles", CLIENTS)
        with c:
            selected_offers = st.multiselect(
                "Offres", sorted({row["offer"] for row in rows})
            )
        rows = [
            row
            for row in rows
            if (not selected_fluid or row["fluid"] in selected_fluid)
            and (not selected_client or row["client"] in selected_client)
            and (not selected_offers or row["offer"] in selected_offers)
        ]
        if rows:
            periods = sorted({row["month"] for row in rows})
            period = st.selectbox(
                "Mois des indicateurs", periods, index=len(periods) - 1
            )
            columns = st.columns(3)
            for column, (field, title) in zip(columns, PORTFOLIO_FIELDS.items()):
                total = sum(
                    decimal_value(row[field]) for row in rows if row["month"] == period
                )
                column.metric(
                    title,
                    f"{total:,.2f}".replace(",", " ")
                    if field == "volume"
                    else f"{int(total):,}".replace(",", " "),
                    border=True,
                )
            a, b = st.columns(2)
            with a:
                metric = st.selectbox(
                    "Indicateur du graphique",
                    tuple(PORTFOLIO_FIELDS),
                    format_func=PORTFOLIO_FIELDS.__getitem__,
                )
            grouping = {"fluid": "Fluide", "client": "Clientèle", "offer": "Offre"}
            with b:
                breakdown = st.selectbox(
                    "Découpage", tuple(grouping), format_func=grouping.__getitem__
                )
            trend = {}
            for row in rows:
                key = (row["month"], row[breakdown])
                trend[key] = trend.get(key, 0) + float(row[metric])
            label = PORTFOLIO_FIELDS[metric]
            st.line_chart(
                [
                    {"Mois": month, "Segment": segment, label: value}
                    for (month, segment), value in sorted(trend.items())
                ],
                x="Mois",
                y=label,
                color="Segment",
            )
            st.dataframe(
                [
                    {
                        "Mois": row["month"],
                        "Offre": row["offer"],
                        "Fluide": row["fluid"],
                        "Clientèle": row["client"],
                        **{
                            title: float(row[field])
                            for field, title in PORTFOLIO_FIELDS.items()
                        },
                    }
                    for row in rows
                ],
                hide_index=True,
                width="stretch",
            )
    else:
        st.info("Saisissez vos premiers relevés mensuels par offre.")
    with st.expander("Saisir un relevé mensuel", expanded=not records):
        if not active_offers:
            st.info("Créez une offre pour saisir un relevé.")
        else:
            code = st.selectbox(
                "Offre",
                list(active_offers),
                format_func=lambda key: f"{active_offers[key]['name']} · {key}",
            )
            day = st.date_input("Mois du relevé", paris_today())
            month = day.strftime("%Y-%m")
            offer_data = next(item for item in offers if item["data"]["code"] == code)
            key = f"{offer_data['id']}:{month}"
            record = next((item for item in records if item["id"] == key), None)
            initial = record["data"] if record else {}
            with st.form(f"portfolio-{key}-{record['revision'] if record else 0}"):
                values = {
                    field: st.text_input(label, initial.get(field, ""))
                    for field, label in PORTFOLIO_FIELDS.items()
                }
                if st.form_submit_button("Enregistrer le relevé", type="primary"):

                    def save():
                        data = {
                            field: numeric(value, PORTFOLIO_FIELDS[field])
                            for field, value in values.items()
                        }
                        if any(
                            decimal_value(data[field]) % 1
                            for field in ("contracts", "churn")
                        ):
                            raise ValueError("Le nombre de contrats doit être entier.")
                        offer = offer_data["data"]
                        data.update(
                            month=month,
                            offer=code,
                            fluid=offer["fluid"],
                            client=offer["client"],
                        )
                        workspace.put(
                            "portfolio",
                            key,
                            data,
                            record["revision"] if record else None,
                        )

                    persist(save)
    with st.expander("Historique des saisies"):
        events = workspace.history("portfolio")
        if events:
            st.dataframe(
                [
                    {
                        "Enregistré": item["recorded_at"],
                        "Révision": item["revision"],
                        "Mois": item["data"]["month"],
                        "Offre": item["data"]["offer"],
                        "Contrats": item["data"]["contracts"],
                        "Résiliations": item["data"]["churn"],
                        "MWh": item["data"]["volume"],
                    }
                    for item in events
                ],
                hide_index=True,
                width="stretch",
            )
