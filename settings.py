"""Paramètres de nomenclature et contrôles des références utilisées."""

from copy import deepcopy

import streamlit as st

from domain import catalogue_data, fluid_options, fluids, tariff_rows
from management_costs import fixed_settings
from ttc_ui import settings_ttc
from ui_v2 import profile_page


def catalogue_form(workspace, stored, records, profiles, persist):
    current = catalogue_data()
    types = ("Fluide", "Option", "Puissance ou zone")
    with st.popover("Ajouter", icon=":material/add:", type="primary"):
        kind = st.selectbox("Type d’élément", types, key="catalogue-add-kind")
        fluid = (
            st.selectbox("Fluide", fluids(), key="catalogue-add-fluid")
            if kind != "Fluide"
            else None
        )
        option = (
            st.selectbox("Option", fluid_options(fluid), key="catalogue-add-option")
            if kind == "Puissance ou zone"
            else None
        )
        catalogue_editor(
            workspace,
            stored,
            records,
            profiles,
            persist,
            "Ajouter",
            kind,
            fluid,
            option,
            None,
        )
    kind = st.selectbox("Type d’élément à gérer", types)
    choices = []
    for fluid, entry in current.items():
        if kind == "Fluide":
            choices.append((fluid, None, None))
        else:
            for option, dimensions in entry["options"].items():
                choices.extend(
                    (fluid, option, dimension)
                    for dimension in (
                        dimensions if kind == "Puissance ou zone" else [None]
                    )
                )
    selector, edit, delete = st.columns((5, 1, 1), vertical_alignment="bottom")
    selected = selector.selectbox(
        "Élément à modifier",
        (None, *choices),
        key=f"catalogue-target-{kind}",
        format_func=lambda value: (
            " · ".join(filter(None, value)) if value else "Choisir un élément"
        ),
    )
    for column, operation, icon in (
        (edit, "Modifier", "edit"),
        (delete, "Supprimer", "delete"),
    ):
        with (
            column,
            st.popover(operation, icon=f":material/{icon}:", disabled=selected is None),
        ):
            if selected:
                catalogue_editor(
                    workspace,
                    stored,
                    records,
                    profiles,
                    persist,
                    operation,
                    kind,
                    *selected,
                )
    st.dataframe(
        [
            {
                "Fluide": fluid,
                "Famille": data["family"],
                "Option": option,
                "Puissances / zones": ", ".join(dims),
            }
            for fluid, data in current.items()
            for option, dims in data["options"].items()
        ],
        hide_index=True,
        width="stretch",
    )


def catalogue_editor(
    workspace,
    stored,
    records,
    profiles,
    persist,
    operation,
    kind,
    existing_fluid,
    option,
    old_dim,
):
    current = catalogue_data()
    with st.form(
        f"catalog-settings-{kind}-{operation}-{existing_fluid}-{option}-{old_dim}"
    ):
        if kind == "Fluide" and operation == "Ajouter":
            model = st.selectbox("Famille de calcul", ("Électricité", "Gaz"))
        name = (
            st.text_input("Nouveau nom ou valeur", max_chars=50).strip()
            if operation != "Supprimer"
            else ""
        )
        if operation == "Supprimer":
            st.write(
                "Supprimer « "
                + " · ".join(filter(None, (existing_fluid, option, old_dim)))
                + " » ?"
            )
        confirmed = (
            st.checkbox("Confirmer la suppression")
            if operation == "Supprimer"
            else True
        )
        if st.form_submit_button("Enregistrer", type="primary"):

            def save():
                if not confirmed or (operation != "Supprimer" and not name):
                    raise ValueError(
                        "Renseignez la valeur ou confirmez la suppression."
                    )
                updated = deepcopy(current)
                if kind == "Puissance ou zone" and operation != "Supprimer":
                    gas = current[existing_fluid]["family"] == "Gaz"
                    number = name.removeprefix("Z") if gas else name
                    if (
                        not number.isascii()
                        or not number.isdecimal()
                        or int(number) <= 0
                    ):
                        raise ValueError(
                            "Saisissez une puissance entière positive ou une zone au format Z1."
                        )
                    value = f"Z{int(number)}" if gas else str(int(number))
                else:
                    value = name
                if operation != "Ajouter":
                    for data in [item["data"] for item in profiles]:
                        if (
                            data["fluid"] == existing_fluid
                            and (not option or data["option"] == option)
                            and (not old_dim or data["dimension"] == old_dim)
                        ):
                            raise ValueError(
                                "Cette valeur est utilisée par un profil client."
                            )
                    for record in records:
                        data = record["data"]
                        if data["fluid"] != existing_fluid:
                            continue
                        if kind == "Fluide" or any(
                            (not option or row["option"] == option)
                            and (not old_dim or row["dimension"] == old_dim)
                            for grid in data["grids"]
                            for row in tariff_rows(grid)
                        ):
                            raise ValueError(
                                "Cette valeur est utilisée par une offre ou une grille."
                            )
                if kind == "Fluide":
                    if value in updated or (
                        operation == "Supprimer" and len(updated) == 1
                    ):
                        raise ValueError(
                            "Fluide déjà présent ou dernier fluide du catalogue."
                        )
                    if operation == "Ajouter":
                        from domain import DEFAULT_CATALOGUE

                        updated[value] = deepcopy(DEFAULT_CATALOGUE[model])
                    elif operation == "Modifier":
                        updated[value] = updated.pop(existing_fluid)
                    else:
                        updated.pop(existing_fluid)
                elif kind == "Option":
                    opts = updated[existing_fluid]["options"]
                    if value in opts or (operation == "Supprimer" and len(opts) == 1):
                        raise ValueError(
                            "Option déjà présente ou dernière option du fluide."
                        )
                    if operation == "Ajouter":
                        opts[value] = list(next(iter(opts.values())))
                    elif operation == "Modifier":
                        opts[value] = opts.pop(option)
                    else:
                        opts.pop(option)
                else:
                    values = updated[existing_fluid]["options"][option]
                    if value in values or (
                        operation == "Supprimer" and len(values) == 1
                    ):
                        raise ValueError(
                            "Valeur déjà présente ou dernière valeur de l’option."
                        )
                    if old_dim:
                        values.remove(old_dim)
                    if operation != "Supprimer":
                        values.append(value)
                    values.sort(key=lambda entry: int(entry.removeprefix("Z")))
                workspace.put(
                    "catalogue", "main", updated, stored["revision"] if stored else None
                )

            persist(save)


def settings_page(workspace, stored, profiles, records, persist):
    tab = st.segmented_control(
        "Paramètres",
        (
            "Profils clients",
            "Fluides, options et puissances",
            "Formules de prix",
            "Coûts fixes elec",
            "Coûts fixes gaz",
        ),
        default="Profils clients",
    )
    if tab == "Fluides, options et puissances":
        catalogue_form(workspace, stored, records, profiles.list(), persist)
    elif tab in ("Coûts fixes elec", "Coûts fixes gaz"):
        fixed_settings(
            workspace, persist, "Gaz" if tab.endswith("gaz") else "Électricité"
        )
    elif tab == "Formules de prix":
        settings_ttc(workspace, persist)
    else:
        profile_page(profiles, persist)
