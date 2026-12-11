"""Écrans V2 du registre tarifaire."""

from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

from analytics import (
    compare_grids,
    grid_snapshots,
    offer_summary,
    predecessor_snapshots,
)
from domain import (
    PRICE_LABELS,
    decimal_value,
    family,
    fluid_options,
    fluids,
    option_dimensions,
    price_fields,
    tariff_row,
    tariff_rows,
)
from pricing import validate_profile
from views import export_csv, export_pdf, export_xlsx, formatted_price, price_precision

PARIS = ZoneInfo("Europe/Paris")


def euro(value):
    return f"{value:,.2f} €".replace(",", " ").replace(".", ",")


def overview(records):
    summary = offer_summary(records)
    active_offers = sum(row["Grilles actives"] > 0 for row in summary)
    counts = st.columns(3)
    counts[0].metric("Offres actives", active_offers, border=True)
    counts[1].metric(
        "Grilles actives", sum(row["Grilles actives"] for row in summary), border=True
    )
    counts[2].metric(
        "Offres en commercialisation",
        sum(row["En commercialisation"] > 0 for row in summary),
        border=True,
    )
    st.caption(
        "Actives = en commercialisation ou en application, selon le statut enregistré."
    )
    if summary:
        with st.expander("Liste des offres du portefeuille"):
            st.dataframe(
                [
                    {
                        key: value
                        for key, value in row.items()
                        if not key.startswith("_")
                    }
                    for row in summary
                ],
                hide_index=True,
                width="stretch",
            )


def margin_page(records):
    include_expired = st.checkbox("Inclure les grilles échues")
    summary = offer_summary(records, include_expired)
    periods = sorted({period for row in summary for period, _ in row["_margins"]})
    if not periods:
        planned, actual = st.columns(2)
        planned.metric("Marge théorique HT", "—", border=True)
        actual.metric("Marge réalisée HT", "—", border=True)
        st.info(
            "Renseignez une période, un revenu et un coût HT dans Saisir les marges par grille."
        )
        return
    period = st.selectbox(
        "Période des montants saisis", periods, index=len(periods) - 1
    )
    columns = st.columns(2)
    results = []
    for row in summary:
        planned = row["_margins"].get((period, "théorique"))
        actual = row["_margins"].get((period, "réalisée"))
        if planned is not None or actual is not None:
            results.append(
                {
                    "Offre": row["Offre"],
                    "Identifiant": row["Identifiant"],
                    "Marge théorique HT (€)": None
                    if planned is None
                    else float(planned),
                    "Marge réalisée HT (€)": None if actual is None else float(actual),
                }
            )
    for col, label in zip(columns, ("Marge théorique HT (€)", "Marge réalisée HT (€)")):
        values = [row[label] for row in results if row[label] is not None]
        col.metric(
            label.removesuffix(" (€)"),
            "—" if not values else euro(sum(values)),
            border=True,
        )
        col.caption(f"{len(values)} offre(s) renseignée(s)")
    st.caption(
        "Revenus moins coûts, cumulés par offre et par période pour les grilles renseignées dans le périmètre sélectionné."
    )
    st.dataframe(results, hide_index=True, width="stretch")


def downloads(records, key, filename="grilles-tarifaires", title=None):
    st.download_button(
        "Excel (.xlsx)",
        key=f"xlsx-{key}",
        data=export_xlsx(records, title or "Grilles"),
        file_name=f"{filename}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        on_click="ignore",
    )
    st.download_button(
        "CSV (.csv)",
        key=f"csv-{key}",
        data=export_csv(records),
        file_name=f"{filename}.csv",
        mime="text/csv",
        on_click="ignore",
    )
    st.download_button(
        "PDF (.pdf)",
        key=f"pdf-{key}",
        data=export_pdf(records, title),
        file_name=f"{filename}.pdf",
        mime="application/pdf",
        on_click="ignore",
    )


def export_menu(records, key, title):
    from views import rectangular

    with st.popover("Exporter", icon=":material/download:", disabled=not records):
        if records:
            downloads(rectangular(records), key, key, title)


def profile_page(repository, persist):
    records = {item["id"]: item for item in repository.list()}
    with st.popover("Ajouter un profil", icon=":material/add:", type="primary"):
        profile_editor(repository, persist)
    select, edit, delete = st.columns((5, 1, 1), vertical_alignment="bottom")
    selected = select.selectbox(
        "Profil à modifier",
        (None, *records),
        format_func=lambda key: (
            records[key]["data"]["name"] if key else "Choisir un profil"
        ),
    )
    record = records.get(selected)
    with edit, st.popover("Modifier", icon=":material/edit:", disabled=not record):
        if record:
            profile_editor(repository, persist, record)
    with delete, st.popover("Supprimer", icon=":material/delete:", disabled=not record):
        if record:
            st.write(f"Supprimer le profil « {record['data']['name']} » ?")
            if st.button(
                "Confirmer la suppression",
                key=f"delete-profile-{selected}",
                type="primary",
            ):
                persist(lambda: repository.delete(record))
    if records:
        st.subheader("Profils enregistrés")
        st.dataframe(
            [
                {
                    "Profil": item["data"]["name"],
                    "Fluide": item["data"]["fluid"],
                    "Option": item["data"]["option"],
                    "Puissance / Zone": item["data"]["dimension"],
                    "MWh/an": float(item["data"]["volume"]),
                    "Part HC (%)": float(item["data"]["hc_share"]),
                }
                for item in records.values()
            ],
            hide_index=True,
            width="stretch",
        )


def profile_editor(repository, persist, record=None):
    initial = (
        record["data"]
        if record
        else {
            "name": "",
            "fluid": fluids()[0],
            "option": "Base",
            "dimension": "6",
            "volume": "",
            "hc_share": "0",
        }
    )
    key = f"{record['id']}-{record['revision']}" if record else "new"
    fluid, option, dimension = st.columns(3)
    with fluid:
        chosen_fluid = st.selectbox(
            "Fluide",
            fluids(),
            index=fluids().index(initial["fluid"]),
            key=f"fluid-{key}",
        )
    with option:
        options = fluid_options(chosen_fluid)
        chosen_option = st.selectbox(
            "Option",
            options,
            index=options.index(initial["option"])
            if initial["option"] in options
            else 0,
            key=f"option-{key}-{chosen_fluid}",
        )
    with dimension:
        dimensions = option_dimensions(chosen_fluid, chosen_option)
        chosen_dimension = st.selectbox(
            "Puissance (kVA)" if family(chosen_fluid) == "Électricité" else "Zone",
            dimensions,
            index=dimensions.index(initial["dimension"])
            if initial["dimension"] in dimensions
            else 0,
            key=f"dimension-{key}-{chosen_option}",
        )
    with st.form(f"profile-{key}-{chosen_option}"):
        name = st.text_input("Nom du profil", initial["name"], max_chars=120)
        volume = st.text_input("Consommation annuelle (MWh)", initial["volume"])
        share = (
            st.text_input("Part des heures creuses (%)", initial["hc_share"])
            if chosen_option == "HP/HC"
            else "0"
        )
        if st.form_submit_button("Enregistrer le profil", type="primary"):

            def save():
                profile = {
                    "name": name.strip(),
                    "fluid": chosen_fluid,
                    "option": chosen_option,
                    "dimension": chosen_dimension,
                    "volume": str(decimal_value(volume)),
                    "hc_share": str(decimal_value(share)),
                }
                validate_profile(profile)
                repository.save(profile, record)

            persist(save)


def version_page(events, current_offer=None):
    snapshots = grid_snapshots(events)
    if not snapshots:
        st.info(
            "Les versions s’affichent à partir du premier enregistrement d’une grille."
        )
        return
    grid_id = st.selectbox(
        "Grille à analyser",
        list(snapshots),
        format_func=lambda key: f"{snapshots[key][-1]['grid']['name']} · {key[:8]}",
    )
    versions = snapshots[grid_id]
    latest = versions[-1]
    predecessors = predecessor_snapshots(snapshots, grid_id)
    choices = predecessors + versions

    def label(version):
        event = version["event"]
        when = event["happened_at"].astimezone(PARIS)
        return (
            f"R{event['revision']} · {when:%d/%m/%Y %H:%M} · {version['grid']['name']}"
        )

    tabs = st.tabs(("Évolution des prix", "Comparer des versions"))
    with tabs[0]:
        dimensions = list(
            dict.fromkeys(
                (row["option"], row["dimension"])
                for part in choices
                for row in tariff_rows(part["grid"])
            )
        )
        a, b = st.columns(2)
        with a:
            option, dimension = st.selectbox(
                "Option et puissance / zone",
                dimensions,
                format_func=lambda value: " · ".join(value),
            )
        with b:
            fields = price_fields(option)
            field = st.selectbox(
                "Tarif suivi", fields, format_func=PRICE_LABELS.__getitem__
            )
        current_row = tariff_row(latest["grid"], option, dimension) or {}
        st.caption(f"Dernière valeur enregistrée · {current_row.get(field, '—')}")
        points = [
            {
                "Révision": part["event"]["revision"],
                "Grille": part["grid"]["name"],
                "Date": part["event"]["happened_at"]
                .astimezone(PARIS)
                .strftime("%d/%m/%Y %H:%M:%S"),
                "Prix": float(row[field]),
            }
            for part in choices
            if (row := tariff_row(part["grid"], option, dimension)) is not None
            and field in row
        ]
        if points:
            chart = (
                alt.Chart(pd.DataFrame(points))
                .mark_line(point=True, color="#54DDBC")
                .encode(
                    x=alt.X("Révision:O"),
                    y=alt.Y(
                        "Prix:Q", title=PRICE_LABELS[field], scale=alt.Scale(zero=False)
                    ),
                    tooltip=[
                        "Révision:O",
                        "Grille:N",
                        "Date:N",
                        alt.Tooltip("Prix:Q", format=".6f"),
                    ],
                )
                .properties(height=220)
            )
            st.altair_chart(chart, width="stretch")
        else:
            st.info(
                "Aucune valeur enregistrée pour ce tarif sur cette puissance ou zone."
            )
    with tabs[1]:
        if len(choices) < 2:
            st.info(
                "Une deuxième version ou une grille précédente est nécessaire pour comparer."
            )
            return
        default = len(choices) - 2
        a, b = st.columns(2)
        with a:
            before = st.selectbox(
                "Version avant",
                list(range(len(choices))),
                index=default,
                format_func=lambda index: label(choices[index]),
            )
        with b:
            after = st.selectbox(
                "Version après",
                list(range(len(choices))),
                index=len(choices) - 1,
                format_func=lambda index: label(choices[index]),
            )
        show_differences(choices[before], choices[after])
    if current_offer is not None and not any(
        grid["id"] == grid_id for grid in current_offer["grids"]
    ):
        st.caption("Cette grille est conservée dans l’historique après suppression.")


def show_differences(before, after):
    differences = compare_grids(before, after)
    if not differences:
        st.info("Aucun écart entre ces deux états.")
        return
    colors = {"Ajouté": "#86F2CE", "Retiré": "#FFAAA5", "Modifié": "#F9D68B"}
    for difference in differences:
        label = difference["Champ"]
        if price_precision(label) is not None:
            for column in ("Avant", "Après"):
                difference[column] = formatted_price(difference[column], label)
    table = pd.DataFrame(differences)

    def row_styles(row):
        styles = {"Type": f"color: {colors[row['Type']]}; font-weight: bold"}
        if row["Type"] != "Retiré":
            styles["Après"] = "color: #86F2CE; background-color: #173B35"
        if row["Type"] != "Ajouté":
            styles["Avant"] = "color: #FFAAA5; background-color: #40282D"
        return pd.Series(styles)

    styled = table.style.apply(row_styles, axis=1)
    st.dataframe(styled, hide_index=True, width="stretch")
