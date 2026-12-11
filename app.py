"""Interface Streamlit du registre tarifaire."""

import hashlib
import json
import logging
import os
import re
from copy import deepcopy
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
import streamlit as st

from accounts import audit, check_session, current_actor, manage_accounts, write_actor
from advanced import FIXED, VARIABLE
from analysis_page import analyses_page, executive, shift_months
from analytics import compare_grids, grid_snapshots
from demo import complete_profitability_examples, seed_catalogue
from domain import (
    CLIENTS,
    DEFAULT_CATALOGUE,
    MODES,
    PRICE_LABELS,
    STATUSES,
    configure_catalogue,
    decimal_value,
    duplicate_offer,
    family,
    fluid_options,
    fluids,
    grid_dimensions,
    grid_mode,
    identifier,
    matching,
    offer_modes,
    offer_status,
    option_dimensions,
    paris_today,
    price,
    price_fields,
    sorted_grids,
    target_row,
    tariff_rows,
)
from grid_margins import stored_gross_margin
from indexation import apply_indexation
from management_costs import (
    component_defaults,
    consolidate_origins,
    fixed_for_option,
    line_costs,
)
from market import market_page
from pricing import (
    GROSS_MARGIN_HELP,
    annual_bill,
    annual_economics,
    complete_prices,
    gross_pdl,
)
from profiles_repository import PostgresProfiles
from repository import Change, PostgresOffers
from scenarios import simulators_page
from settings import settings_page
from shared_costs import market_defaults, shared_prices, shared_snapshot
from tax_schedules import FTAS
from theme import apply_theme
from ttc import (
    SOLD_HTT,
    annual_taxes,
    apply_tariff_batch,
    automatic_grid,
    calculated_row,
    from_costs,
    line_fta,
    normalize_policy,
    standard_policy,
)
from ui_v2 import (
    downloads,
    export_menu,
    show_differences,
    version_page,
)
from views import formatted_price, price_records, tariff_column_config
from workspace import Workspace

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
st.set_page_config(page_title="Énergie Pricing", layout="wide")


def persist(operation):
    try:
        workspace = Workspace(PostgresOffers(os.environ.get("DATABASE_URL")).connect)
        actor = write_actor(workspace)
        operation()
        if not actor.get("local"):
            audit(
                workspace, actor["email"], operation.__qualname__.split(".<locals>")[0]
            )

    except psycopg.errors.UniqueViolation:
        st.error("Cet identifiant d’offre est déjà utilisé.")
    except ValueError as exc:
        st.error(str(exc))
    except psycopg.Error as exc:
        logger.error("Écriture PostgreSQL impossible (%s)", type(exc).__name__)
        st.error("Écriture impossible. Vérifiez la disponibilité de PostgreSQL.")
    else:
        st.session_state["notice"] = "Modification enregistrée."
        st.rerun()


def choose(label, values, initial, **kwargs):
    return st.selectbox(label, values, index=values.index(initial), **kwargs)


def tariff_table(records, key=None, compact=False):
    if not records:
        st.info("Aucune ligne tarifaire à afficher.")
        return
    visible = records
    if compact:
        columns = (
            "Option",
            "Puissance (kVA) / Zone",
            *(
                label
                for label in PRICE_LABELS.values()
                if any(row.get(label) is not None for row in records)
            ),
        )
        visible = [{name: row[name] for name in columns} for row in records]
    if key is not None:
        with st.popover(
            "", icon=":material/download:", help="Télécharger en Excel, CSV ou PDF"
        ):
            downloads(records, key)
    st.dataframe(
        visible,
        hide_index=True,
        width="stretch",
        height=min(560, 40 + len(records) * 36),
        column_config=tariff_column_config(visible[0]),
    )


def offer_form(repository, record=None):
    current = record["data"] if record else None
    initial = current or {
        "code": "",
        "name": "",
        "fluid": fluids()[0],
        "client": CLIENTS[0],
        "mode": MODES[0],
        "months": 12,
        "supplier": "",
        "grd": "",
        "grids": [],
    }
    key = f"offer-{record['id']}-{record['revision']}" if record else "new-offer"
    with st.form(key, clear_on_submit=False):
        left, right = st.columns(2)
        with left:
            code = st.text_input(
                "Identifiant de l’offre", initial["code"], max_chars=80
            )
            name = st.text_input("Nom commercial", initial["name"], max_chars=160)
            supplier = st.text_input("Fournisseur", initial["supplier"], max_chars=120)
            grd = st.text_input("GRD", initial["grd"], max_chars=120)
        with right:
            fluid = choose(
                "Fluide", fluids(), initial["fluid"], disabled=bool(initial["grids"])
            )
            client = choose("Type de clientèle", CLIENTS, initial["client"])
            market = st.selectbox(
                "Marché",
                ("Française", "Coin"),
                index=int(initial.get("market") == "Coin"),
            )
            renew_only = st.checkbox(
                "Offre réservée au renouvellement",
                value=initial.get("renewal_only", False),
                disabled=bool(initial["grids"]),
            )
            months = st.number_input(
                "Durée de l’offre (mois)",
                1,
                600,
                initial["months"],
            )
        submitted = st.form_submit_button("Enregistrer l’offre", type="primary")
    if submitted:
        data = {
            "code": code.strip(),
            "name": name.strip(),
            "supplier": supplier.strip(),
            "grd": grd.strip(),
            "fluid": fluid,
            "client": client,
            "mode": initial.get("mode", MODES[0]),
            "market": market,
            "renewal_only": renew_only,
            "months": months,
            "grids": initial["grids"],
        }
        if record:
            persist(
                lambda: save_offer(repository, record, data, "Modification de l’offre")
            )
        else:

            def create():
                repository.create(data)
                close_action()

            persist(create)


def save_offer(repository, record, data, action, deleted=False):
    repository.save(
        Change(str(record["id"]), record["revision"], data, action, deleted)
    )


def index_gap_text(value, reference, legacy=""):
    if not value:
        return legacy
    if not reference:
        raise ValueError("Renseignez le pourcentage et le référentiel de l’écart.")
    number = decimal_value(value.replace("−", "-"))
    if abs(number) > 10000:
        raise ValueError(
            "L’écart à l’indice doit être compris entre −10 000 % et +10 000 %."
        )
    return f"{number.normalize():+f} % {reference}".replace(".", ",")


def grid_form(
    repository,
    record,
    policy,
    grid=None,
    clone=False,
    records=(),
    shared=(),
    defaults=None,
):
    offer = record["data"]
    initial = grid or {
        "name": "",
        "status": STATUSES[0],
        "start": None,
        "end": None,
        "previous": None,
        "position": None,
        "rows": [],
    }
    draft_edit = bool(grid and grid["status"] == STATUSES[3] and not clone)
    editing = grid is not None and not clone
    key = f"{record['id']}-{record['revision']}-{grid['id'] if grid else 'new'}-{clone}"
    old_prices = {
        (row["option"], row["dimension"]): row for row in tariff_rows(initial)
    }
    snapshot = initial.get("ttc_policy")
    selected_policy = None
    policy_key = "manual"
    model = family(offer["fluid"])
    catalogue_data = defaults or {}
    policy = policy.get(model) if policy and model in policy else policy
    date_column, _, _ = st.columns(3)
    default_start = (
        date.fromisoformat(initial["start"]) if initial["start"] else paris_today()
    )
    start = date_column.date_input(
        "Date d’application", default_start, format="DD/MM/YYYY", key=f"grid-date-{key}"
    )
    tariff_day = max(
        start.isoformat(), (initial.get("indexation") or {}).get("reference_date", "")
    )
    preview = False
    with st.container():
        st.markdown("**Informations générales**")
        identity, external, state = st.columns(3)
        name = identity.text_input(
            "Nom de la grille",
            f"{initial['name']} (copie)" if clone else initial["name"],
            max_chars=160,
        )
        haugazel = external.text_input(
            "ID Haugazel",
            initial.get("haugazel_id", "") if not clone else "",
            max_chars=120,
        )
        with state:
            status = choose(
                "Statut",
                STATUSES[:3],
                initial.get("publish_status", STATUSES[0])
                if initial["status"] == STATUSES[3]
                else initial["status"],
            )
        last_day, tariff_mode, next_grid = st.columns(3)
        default_end = date.fromisoformat(initial["end"]) if initial["end"] else None
        if default_end and default_end < default_start:
            default_end = None
        end = last_day.date_input(
            "Fin de commercialisation",
            default_end,
            format="DD/MM/YYYY",
        )
        with tariff_mode:
            indexation = choose(
                "Indexation de la grille", MODES, grid_mode(offer, initial)
            )
        note = st.text_area(
            "Note (facultative)", initial.get("note", ""), max_chars=2000, height=75
        )
        destinations = {
            item["id"]: f"{entry['data']['name']} · {item['name']}"
            for entry in records
            if entry["data"]["fluid"] == offer["fluid"]
            for item in entry["data"]["grids"]
            if item["status"] != STATUSES[3] and (not grid or item["id"] != grid["id"])
        }
        previous = (
            (initial.get("previous") or initial.get("draft_previous"))
            if editing
            else None
        )
        with next_grid:
            renewal = choose(
                "Grille de renouvellement",
                (None, *destinations),
                initial.get("renewal")
                if initial.get("renewal") in destinations and not clone
                else None,
                format_func=lambda value: destinations.get(value, "Aucune"),
            )
        selections = {}
        st.markdown("**Barèmes applicables**")
        kinds = (
            ("TURPE", "Accise électricité", "Capacité")
            if model == "Électricité"
            else ("ATRT", "ATRD", "Accise gaz")
        )
        saved_shared = initial.get("shared_costs") or (snapshot or {}).get("shared", {})
        dated = {(item["data"]["kind"], item["data"]["date"]): item for item in shared}
        for kind, data in saved_shared.items():
            dated.setdefault((kind, data["date"]), {"data": data})
        available_shared = tuple(dated.values())
        for column, kind in zip(st.columns(3), kinds):
            dates = sorted(
                (day for model_kind, day in dated if model_kind == kind), reverse=True
            )
            selected_date = saved_shared.get(kind, {}).get("date")
            if dates:
                with column:
                    selections[kind] = choose(
                        kind,
                        (None, *dates),
                        selected_date,
                        format_func=lambda value: (
                            display_date(value)
                            if value
                            else "Selon la date d’application"
                        ),
                        key=f"barème-{key}-{kind}",
                    )
            else:
                column.markdown(f"**{kind}**")
                column.caption("Aucun barème enregistré")
        if not all(
            any(model_kind == kind for model_kind, _ in dated) for kind in kinds
        ):
            st.caption(
                "Ajoutez les barèmes manquants dans Marché & Référentiels si votre mode de calcul les utilise."
            )
        legacy = initial.get("index_gap", "")
        parsed = re.fullmatch(
            r"\s*([+−-]?[0-9]+(?:[.,][0-9]+)?)\s*%\s*(TRVE|PRVG)\s*",
            legacy,
            re.IGNORECASE,
        )
        st.markdown("**Référentiel et indexation**")
        a, b, _ = st.columns(3)
        with a:
            gap = st.text_input(
                "Écart à l’indice (%)",
                parsed[1].replace("−", "-") if parsed else "",
                placeholder="−5 ou +5",
                max_chars=24,
            ).strip()
        with b:
            indexes = (None, "TRVe", "PRVG")
            current_index = (
                {"TRVE": "TRVe", "PRVG": "PRVG"}.get(parsed[2].upper())
                if parsed
                else ("PRVG" if model == "Gaz" else "TRVe")
            )
            benchmark = choose(
                "Référentiel",
                indexes,
                current_index,
                format_func=lambda value: value or "Aucun",
            )
        if legacy and not parsed:
            st.caption(f"Écart historique · {legacy}")
        model = family(offer["fluid"])
        defaults = deepcopy(catalogue_data.get(model, {}))
        defaults.setdefault("variable", {}).update(
            market_defaults(
                catalogue_data.get("market_costs", ()), model, start.isoformat()
            )
        )
        saved_components = initial.get("components", {})
        saved_template = initial.get("component_template", {})
        if editing and saved_components and not saved_template:
            defaults = {
                group: {
                    field: next(iter(amounts))
                    for field in labels
                    if len(
                        amounts := {
                            component.get(group, {}).get(field, "")
                            for component in saved_components.values()
                        }
                    )
                    == 1
                }
                for group, labels in (("fixed", FIXED), ("variable", VARIABLE[model]))
            }
        margin_target = initial.get("target_margin") or "0"
        st.markdown("**Composantes de la grille**")
        st.caption(
            "Les coûts fixes viennent des paramètres et les coûts variables du marché à la date d’application."
        )
        component_inputs = {}
        for group, labels, heading, unit in (
            ("fixed", FIXED, "Coûts fixes", "€/an"),
            ("variable", VARIABLE[model], "Coûts variables", "€/MWh"),
        ):
            st.markdown(f"##### {heading}")
            labels = dict(labels)
            blocked = {"fixed_network", "network", "capacity"}
            if model == "Gaz" and group == "fixed":
                labels.update(
                    {
                        "irrecoverable_t1": "Irrécouvrables T1",
                        "irrecoverable_t2": "Irrécouvrables T2",
                        "bad_debt_t1": "Bad debt T1",
                        "bad_debt_t2": "Bad debt T2",
                    }
                )
                blocked.update(("bad_debt", "irrecoverable", "investment"))
            visible = [
                (field, label)
                for field, label in labels.items()
                if field not in blocked
            ]
            fields = component_inputs.setdefault(group, {})
            for offset in range(0, len(visible), 3):
                for column, (field, label) in zip(
                    st.columns(3), visible[offset : offset + 3]
                ):
                    fields[field] = column.text_input(
                        f"{label} · {unit}",
                        str(
                            initial.get("component_template", {})
                            .get(group, {})
                            .get(field, defaults.get(group, {}).get(field, ""))
                        ),
                        key=f"grid-comp-{key}-{start.isoformat()}-{group}-{field}",
                    )
        st.markdown("**Tarifs par option**")
        _, construction, _ = st.columns(3, vertical_alignment="center")
        previous_policy = policy["data"] if policy else None
        selected_policy = standard_policy(model, previous_policy)
        fta = selected_policy["fta"]
        if model == "Électricité":
            with st.expander("FTA par puissance"):
                powers = list(
                    dict.fromkeys(
                        power
                        for option in fluid_options(offer["fluid"])
                        for power in option_dimensions(offer["fluid"], option)
                    )
                )
                fta_by_power = {}
                prior = initial.get("ttc_policy", {})
                for offset in range(0, len(powers), 4):
                    for column, power in zip(
                        st.columns(4), powers[offset : offset + 4]
                    ):
                        fta_by_power[power] = column.selectbox(
                            f"{power} kVA",
                            FTAS,
                            index=FTAS.index(line_fta(prior, power)),
                            key=f"fta-{key}-{power}",
                        )
                selected_policy["fta_by_power"] = fta_by_power
        policy_key = f"standard-{fta or 'gaz'}"
        computed = selected_policy is not None
        derive = computed and construction.checkbox(
            "Construire le HTT à partir des composantes et de la marge",
            value=initial.get("cost_pricing", False),
            key=f"cost-price-{key}",
        )
        if computed:
            st.caption(
                "Saisissez le prix vendu HTT, acheminement inclus."
                if selected_policy.get("basis") == SOLD_HTT
                else "Cette grille utilise sa règle enregistrée. Saisissez le HTT de fourniture avant acheminement."
            )
        else:
            st.caption(
                "Renseignez uniquement les tarifs disponibles. La virgule et le point sont acceptés."
            )
        edited = {}
        for option, tab in zip(
            fluid_options(offer["fluid"]), st.tabs(fluid_options(offer["fluid"]))
        ):
            with tab:
                if option == "HSC":
                    st.caption(
                        "Les six plages peuvent être calculées si le barème TURPE contient les montants correspondants."
                    )
                fields = [
                    field
                    for field in price_fields(option)
                    if not computed or field.endswith("_htt")
                ]
                if derive:
                    fields = []
                editor = []
                for dimension in option_dimensions(offer["fluid"], option):
                    existing = old_prices.get((option, dimension), {})
                    editor.append(
                        {
                            "dimension": dimension,
                            **({"Inclure": bool(existing)} if derive else {}),
                            **{field: existing.get(field, "") for field in fields},
                        }
                    )
                edited[option] = st.data_editor(
                    pd.DataFrame(editor),
                    hide_index=True,
                    width="stretch",
                    disabled=["dimension"],
                    key=f"tariffs-{key}-{option}"
                    if not computed
                    else f"tariffs-{key}-{option}-{policy_key}-{derive}",
                    column_config={
                        "dimension": "Puissance (kVA)"
                        if family(offer["fluid"]) == "Électricité"
                        else "Zone",
                        **{
                            field: st.column_config.TextColumn(
                                PRICE_LABELS[field]
                                if not computed
                                or selected_policy.get("basis") == SOLD_HTT
                                else PRICE_LABELS[field].replace(
                                    "Énergie", "Fourniture"
                                ),
                                required=False,
                            )
                            for field in fields
                        },
                    },
                )
        if computed:
            preview = st.button("Calculer un aperçu", key=f"grid-preview-{key}")
        save_draft = (not editing or draft_edit) and st.button(
            "Enregistrer en brouillon", key=f"grid-draft-{key}"
        )
        submitted = st.button(
            "Enregistrer les modifications"
            if editing and not draft_edit
            else "Publier la grille",
            type="primary",
            key=f"grid-publish-{key}",
        )

    def build_template():
        return {
            group: {
                field: format(decimal_value(value), "f")
                for field, value in values.items()
                if value.strip()
            }
            for group, values in component_inputs.items()
        }

    def build_rows():
        effective = (
            normalize_policy(selected_policy["values"], selected_policy["rules"])
            if computed
            else None
        )
        common = shared_snapshot(available_shared, model, tariff_day, selections)
        if computed:
            basis = selected_policy.get("basis")
            if basis:
                effective["basis"] = basis
            if selected_policy.get("formulas"):
                effective["formulas"] = selected_policy["formulas"]
                effective.update(
                    {
                        field: selected_policy[field]
                        for field in (
                            "cta_schedule",
                            "fta",
                            "fta_by_power",
                            "standard2026",
                        )
                        if field in selected_policy
                    }
                )
            required = (
                {"TURPE", "Accise électricité"}
                if model == "Électricité"
                else ({"ATRT", "ATRD"} if derive else set())
                if basis == SOLD_HTT
                else {"ATRT", "ATRD", "Accise gaz"}
            )
            if not effective.get("formulas") and (missing := required - common.keys()):
                labels = ", ".join(sorted(missing))
                raise ValueError(
                    f"Barèmes manquants pour cette date · {labels}. Choisissez une date disponible ou ajoutez les valeurs dans Marché & Référentiels."
                )
            effective["shared"] = common
        rows = []
        for option, table in edited.items():
            for row in table.to_dict("records"):
                try:
                    if derive:
                        if not row.get("Inclure"):
                            continue
                        template = build_template()
                        shared_values = shared_prices(common, row["dimension"], option)
                        variable = dict(template.get("variable", {}))
                        if "capacity" in shared_values:
                            variable["capacity"] = shared_values["capacity"]
                        line = from_costs(
                            option,
                            row["dimension"],
                            fixed_for_option(template.get("fixed", {}), option),
                            variable,
                            margin_target,
                            effective,
                            shared_values,
                        )
                        rows.append(calculated_row(line, effective))
                        continue
                    rates = {
                        field: price(value)
                        for field, value in row.items()
                        if field != "dimension"
                        and not pd.isna(value)
                        and str(value).strip()
                    }
                    if not rates:
                        continue
                    line = {"option": option, "dimension": row["dimension"], **rates}
                    if (
                        computed
                        and model == "Électricité"
                        and not effective.get("formulas")
                        and row["dimension"] not in common["TURPE"]["rows"]
                    ):
                        raise ValueError(
                            "Cette puissance manque dans le barème TURPE sélectionné."
                        )

                    if save_draft and not preview:
                        try:
                            line = calculated_row(line, effective)
                        except ValueError:
                            pass
                    else:
                        line = calculated_row(line, effective)
                    rows.append(line)
                except ValueError as exc:
                    raise ValueError(f"{option} · {row['dimension']} — {exc}") from exc
        return rows, effective

    if preview:
        try:
            rows, _ = build_rows()
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            field: float(value) if field in PRICE_LABELS else value
                            for field, value in row.items()
                        }
                        for row in rows
                    ]
                ).rename(
                    columns={
                        "option": "Option",
                        "dimension": "Puissance (kVA)",
                        **PRICE_LABELS,
                    }
                ),
                column_config=tariff_column_config(PRICE_LABELS.values()),
                hide_index=True,
                width="stretch",
            )

    if submitted or save_draft:

        def save_grid():
            rows, effective = build_rows()
            item = {
                "id": grid["id"] if editing else identifier(),
                "name": name.strip(),
                "status": STATUSES[3] if save_draft else status,
                "mode": indexation,
                "start": start.isoformat(),
                "end": end.isoformat() if end else None,
                "previous": previous,
                "position": None,
                "haugazel_id": haugazel.strip(),
                "renewal": renewal,
                "index_gap": index_gap_text(
                    gap, benchmark, legacy if not parsed else ""
                ),
                "note": note.strip(),
                "rows": rows,
                "catalogue": grid_dimensions(offer["fluid"]),
            }
            if (
                editing
                and initial.get("indexation")
                and initial.get("index_gap") == item["index_gap"]
                and initial.get("mode") == item["mode"]
            ):
                item["indexation"] = initial["indexation"]
            if effective is not None:
                item["ttc_policy"] = effective
            common = shared_snapshot(available_shared, model, tariff_day, selections)
            if common:
                item["shared_costs"] = common
            template = build_template()
            item["cost_pricing"] = derive
            item["target_margin"] = (
                format(decimal_value(margin_target), "f")
                if margin_target.strip()
                else ""
            )
            item["component_template"] = template
            old_components = {
                line: consolidate_origins(deepcopy(values))
                for line, values in initial.get("components", {}).items()
            }
            item["components"] = {}
            for row in rows:
                line = f"{row['option']} · {row['dimension']}"
                existing = old_components.get(line, {})
                item["components"][line] = {
                    "fixed": {
                        **existing.get("fixed", {}),
                        **fixed_for_option(template.get("fixed", {}), row["option"]),
                    },
                    "variable": {
                        **{
                            key: value
                            for key, value in existing.get("variable", {}).items()
                            if key != "cre"
                        },
                        **template.get("variable", {}),
                    },
                    "taxes": deepcopy(existing.get("taxes", {})),
                }
            data = deepcopy(offer)
            if editing:
                for field in ("margin", "position"):
                    if field in grid:
                        item[field] = deepcopy(grid[field])
            if (
                editing
                and initial.get("indexation")
                and item["index_gap"] == initial.get("index_gap")
            ):
                item["indexation"] = initial["indexation"]
            if save_draft:
                item.update(
                    draft_previous=previous,
                    publish_status=status,
                    previous=None,
                )
            if editing:
                index = next(
                    i
                    for i, current in enumerate(data["grids"])
                    if current["id"] == grid["id"]
                )
                data["grids"][index] = item
            else:
                data["grids"].append(item)
            action = (
                "Brouillon enregistré"
                if save_draft
                else "Grille modifiée"
                if editing and not draft_edit
                else "Grille publiée"
            )
            save_offer(repository, record, data, f"{action} · {name.strip()}")
            st.session_state.pop("catalogue_action", None)
            st.session_state.pop("create-library-grid", None)

        persist(save_grid)


STATUS_COLORS = {
    STATUSES[0]: "green",
    STATUSES[1]: "blue",
    STATUSES[2]: "gray",
    STATUSES[3]: "orange",
    "Sans grille": "orange",
}


def status_badge(status):
    st.markdown(f":{STATUS_COLORS[status]}-badge[{status}]")


def fluid_badge(fluid):
    color = "blue" if family(fluid) == "Gaz" else "red"
    return f":{color}-badge[{fluid}]"


def display_date(value):
    return date.fromisoformat(value).strftime("%d/%m/%Y") if value else "—"


def icon_button(icon, key, help_text, callback, *args):
    st.button(
        "",
        icon=f":material/{icon}:",
        key=key,
        help=help_text,
        on_click=callback,
        args=args,
    )


def set_action(action, offer_id=None, grid_id=None):
    st.session_state["catalogue_action"] = (action, offer_id, grid_id)
    close_grid_dialog()
    st.session_state.pop("create-library-grid", None)


def close_action():
    st.session_state.pop("catalogue_action", None)


def row_action_buttons(record, grid=None):
    offer_id = str(record["id"])
    grid_id = grid["id"] if grid else None
    label = "la grille" if grid else "l’offre"
    key = grid_id or offer_id
    actions = [("edit", "Modifier", "edit"), ("content_copy", "Dupliquer", "clone")]
    actions.append(("delete", "Supprimer", "delete"))
    for column, (icon, text, action) in zip(st.columns(len(actions)), actions):
        with column:
            icon_button(
                icon,
                f"{key}-{action}",
                f"{text} {label}",
                set_action,
                action,
                offer_id,
                grid_id,
            )


def catalogue_forms(
    repository, record, action, policy, grid=None, records=(), shared=(), defaults=None
):
    offer = record["data"]
    names = {
        "new-grid": "Nouvelle grille",
        "edit": "Modifier la grille" if grid else "Modifier",
        "clone": "Dupliquer",
        "delete": "Supprimer la grille" if grid else "Supprimer",
    }
    with st.container(border=True):
        heading, close = st.columns((7, 1), vertical_alignment="center")
        heading.subheader(
            f"{names[action]} · {grid['name'] if grid else offer['name']}"
        )
        close.button(
            "Fermer",
            icon=":material/close:",
            key=f"close-{record['id']}-{grid['id'] if grid else 'offer'}",
            on_click=close_action,
        )
        if action == "new-grid" or (grid and action in ("edit", "clone")):
            grid_form(
                repository,
                record,
                policy,
                grid,
                clone=action == "clone",
                records=records,
                shared=shared,
                defaults=defaults,
            )
        elif action == "edit":
            offer_form(repository, record)
        elif action == "clone":
            with st.form(f"duplicate-{record['id']}-{record['revision']}"):
                new_code = st.text_input("Nouvel identifiant", max_chars=80)
                new_name = st.text_input(
                    "Nouveau nom commercial", f"{offer['name']} (copie)", max_chars=160
                )
                if st.form_submit_button(
                    "Dupliquer l’offre et ses grilles", type="primary"
                ):

                    def duplicate():
                        repository.create(
                            duplicate_offer(offer, new_code.strip(), new_name.strip()),
                            "Duplication de l’offre",
                        )
                        close_action()

                    persist(duplicate)
        else:
            st.caption("L’historique conserve les données supprimées.")
            if grid:
                st.caption("Les liens vers cette grille seront retirés.")
            key = (
                f"{record['id']}-{record['revision']}-{grid['id'] if grid else 'offer'}"
            )
            confirmed = st.checkbox(
                "Confirmer la suppression",
                key=f"verify-{key}",
            )
            if st.button(
                "Supprimer la grille" if grid else "Supprimer l’offre",
                disabled=not confirmed,
                key=f"confirm-{key}",
            ):

                def delete():
                    if grid:
                        repository.delete_grid(record, grid)
                    else:
                        save_offer(
                            repository,
                            record,
                            offer,
                            "Suppression de l’offre",
                            deleted=True,
                        )
                    close_action()

                persist(delete)


def indexed_price_history(grid, events):
    archives = []
    previous = None
    for part in grid_snapshots(events).get(grid["id"], ()):
        archived = part["grid"]
        fingerprint = (tariff_rows(archived), archived.get("indexation"))
        if fingerprint != previous:
            archives.append(part)
            previous = fingerprint
    archives.reverse()
    if not archives:
        st.caption("Aucune archive tarifaire.")
        return

    def label(index):
        part = archives[index]
        event = part["event"]
        recorded = event["happened_at"].astimezone(ZoneInfo("Europe/Paris"))
        effect = part["grid"].get("indexation", {}).get("reference_date")
        suffix = f" · indice du {date.fromisoformat(effect):%d/%m/%Y}" if effect else ""
        return f"{recorded:%d/%m/%Y %H:%M} · {event['action']} · r{event['revision']}{suffix}"

    selected = st.selectbox(
        "Mise à jour à consulter",
        range(len(archives)),
        format_func=label,
        key=f"indexed-archive-{grid['id']}",
    )
    part = archives[selected]
    tariff_table(
        price_records(part["offer"], part["grid"]),
        key=f"archive-{grid['id']}-{part['event']['revision']}",
        compact=True,
    )


def update_list_sort(key, field):
    current, direction = st.session_state.get(key, (None, 0))
    st.session_state[key] = (field, (direction + 1) % 3 if current == field else 1)


def sortable_rows(rows, fields, layout, key, default):
    selected, direction = st.session_state.get(key, (None, 0))
    for column, field in zip(st.columns(layout), (*fields, "Actions")):
        if field == "Actions":
            column.caption(field)
            continue
        arrow = (
            (" ↑" if direction == 1 else " ↓")
            if field == selected and direction
            else ""
        )
        column.button(
            f"{field}{arrow}",
            key=f"{key}-{field}",
            type="tertiary",
            on_click=update_list_sort,
            args=(key, field),
        )
    ordered = sorted(rows, key=default)
    if direction and selected in fields:
        get_value = fields[selected]
        present = [row for row in ordered if get_value(row) is not None]
        missing = [row for row in ordered if get_value(row) is None]
        return sorted(present, key=get_value, reverse=direction == 2) + missing
    return ordered


def end_date_text(value):
    today = paris_today()
    display = display_date(value)
    if value and today <= date.fromisoformat(value) < shift_months(today, 1):
        return f":red[{display}]"
    return display


def renewal_badge(flag):
    return " · :violet-badge[Renouv.]" if flag else ""


def grid_library(repository, records, policy, shared, defaults):
    if not records:
        st.info("Créez une offre avant d’ajouter une grille.")
        return
    lookup = {str(record["id"]): record for record in records}
    create, export, filters = st.columns((1, 1, 5))
    with create:
        if st.button("Nouvelle grille", icon=":material/add:", type="primary"):
            st.session_state["create-library-grid"] = True
            close_action()
            close_grid_dialog()
    with filters, st.popover("Filtres", icon=":material/filter_list:"):
        matches, _, _ = grid_filters(records, prefix="library")
    active_grid_filters("library")
    with export:
        export_menu(catalogue_export(records, matches), "grilles", "Grilles tarifaires")
    if st.session_state.get("create-library-grid"):
        with st.container(border=True):
            heading, close = st.columns((7, 1), vertical_alignment="center")
            heading.subheader("Nouvelle grille")
            if close.button("Fermer", icon=":material/close:", key="close-create-grid"):
                st.session_state.pop("create-library-grid", None)
                st.rerun()
            selected = st.selectbox(
                "Offre mère",
                list(lookup),
                format_func=lambda key: lookup[key]["data"]["name"],
            )
            grid_form(
                repository,
                lookup[selected],
                policy,
                records=records,
                shared=shared,
                defaults=defaults,
            )
    action, _, target = st.session_state.get("catalogue_action", (None, None, None))
    entries = []
    selected = st.session_state.get("grid-dialog")
    active = None
    layout = (1.7, 1.9, 1, 1, 0.7, 1.2, 0.9, 0.9, 1.5)
    fields = {
        "Offre": lambda entry: entry[0]["data"]["name"].casefold(),
        "Nom": lambda entry: entry[1]["name"].casefold(),
        "Fluide": lambda entry: entry[0]["data"]["fluid"].casefold(),
        "Tarif": lambda entry: grid_mode(entry[0]["data"], entry[1]).casefold(),
        "Durée": lambda entry: entry[0]["data"]["months"],
        "Statut": lambda entry: STATUSES.index(entry[1]["status"]),
        "Début": lambda entry: entry[1]["start"],
        "Fin": lambda entry: entry[1]["end"],
    }
    if matches:
        entries = sortable_rows(
            list(matches.values()),
            fields,
            layout,
            "sort-grids",
            lambda entry: tuple(
                fields[key](entry)
                for key in ("Statut", "Fluide", "Tarif", "Offre", "Début", "Nom")
            ),
        )
    else:
        st.info("Aucune grille ne correspond aux filtres.")
    for record, grid in entries:
        offer = record["data"]
        key = grid["id"]
        with st.container(
            border=True, key=f"grid-row-{'selected-' if key == selected else ''}{key}"
        ):
            name, version, fluid, mode, duration, status, start, end, actions = (
                st.columns(layout, vertical_alignment="center")
            )
            name.write(offer["name"])
            fluid.markdown(fluid_badge(offer["fluid"]))
            mode.write(grid_mode(offer, grid))
            duration.write(f"{offer['months']} mois")
            grid_label = f"**{grid['name']}**" if key == selected else grid["name"]
            version.markdown(
                grid_label
                + renewal_badge(grid.get("renewal_target") or offer.get("renewal_only"))
            )
            status.markdown(f":{STATUS_COLORS[grid['status']]}-badge[{grid['status']}]")
            start.write(display_date(grid["start"]))
            end.markdown(end_date_text(grid["end"]))
            with actions:
                row_action_buttons(record, grid)
            st.button(
                f"Sélectionner {grid['name']}",
                key=f"select-grid-{key}",
                help=f"Consulter {offer['name']} · {grid['name']}",
                on_click=open_grid_dialog,
                args=(key,),
            )
        if key == selected:
            active = (record, grid)
        if key == target and action:
            catalogue_forms(
                repository, record, action, policy, grid, records, shared, defaults
            )
    if active and not action:
        offer_grid_dialog(
            records, *active, editable=True, policies=policy, repository=repository
        )


def grid_information_fields(record, grid, labels):
    offer = record["data"]
    policy = grid.get("ttc_policy") or {}
    powers = dict.fromkeys(row["dimension"] for row in tariff_rows(grid))
    return {
        "Offre": offer["name"],
        "Fluide": offer["fluid"],
        "Tarif": grid_mode(offer, grid),
        **(
            {
                "FTA par puissance": " · ".join(
                    f"{power} kVA {line_fta(policy, power)}" for power in powers
                )
                or "—"
            }
            if family(offer["fluid"]) == "Électricité" and policy
            else {}
        ),
        "Durée": f"{offer['months']} mois",
        "Grille de renouvellement": "Oui"
        if grid.get("renewal_target") or offer.get("renewal_only")
        else "Non",
        "Statut": grid["status"],
        "ID Haugazel": grid.get("haugazel_id") or "—",
        "Date d’application": display_date(grid["start"]),
        "Fin": display_date(grid["end"]),
        "Grille précédente": labels.get(
            grid.get("previous") or grid.get("draft_previous"), "—"
        ),
        "Renouvellement": labels.get(grid.get("renewal"), "—"),
        "Écart à l’indice": grid.get("index_gap") or "—",
        "Note": grid.get("note") or "—",
        "Barèmes": " · ".join(
            f"{key} {display_date(value['date'])}"
            for key, value in grid.get("shared_costs", {}).items()
        )
        or "—",
    }


def grid_labels(records):
    return {
        item["id"]: f"{entry['data']['name']} · {item['name']}"
        for entry in records
        for item in entry["data"]["grids"]
    }


def catalogue_export(records, matches=None):
    labels = grid_labels(records)
    entries = []
    for record in sorted(
        records,
        key=lambda item: (item["data"]["name"].casefold(), item["data"]["code"]),
    ):
        offer = record["data"]
        grids = sorted_grids(offer["grids"])
        status, end = offer_status(offer)
        common = {
            "Identifiant offre": offer["code"],
            "Offre": offer["name"],
            "Fluide": offer["fluid"],
            "Clientèle": offer["client"],
            "Marché": offer.get("market"),
            "Fournisseur": offer["supplier"],
            "GRD": offer["grd"],
            "Tarification offre": offer_modes(offer),
            "Durée offre (mois)": offer["months"],
            "Statut offre": status,
            "Fin offre": display_date(end),
            "Grilles commercialisées": sum(
                grid["status"] == STATUSES[0] for grid in grids
            ),
            "Grilles en portefeuille": sum(
                grid["status"] == STATUSES[1] for grid in grids
            ),
        }
        if not grids and matches is None:
            entries.append({**common, "Grille": ""})
        for grid in grids:
            if matches is not None and grid["id"] not in matches:
                continue
            row = {
                **common,
                "Grille": grid["name"],
                **grid_information_fields(record, grid, labels),
            }
            prices = price_records(offer, grid) if matches is not None else []
            entries.extend(
                {
                    **row,
                    **{
                        key: tariff[key]
                        for key in (
                            "Option",
                            "Puissance (kVA) / Zone",
                            *PRICE_LABELS.values(),
                        )
                    },
                }
                for tariff in prices
            )
            if not prices:
                entries.append(row)
    return entries


def open_grid_dialog(grid_id):
    close_action()
    st.session_state.pop("create-library-grid", None)
    st.session_state["grid-dialog"] = grid_id


def close_grid_dialog():
    st.session_state.pop("grid-dialog", None)


@st.dialog("Fiche grille", width="large", on_dismiss=close_grid_dialog)
def offer_grid_dialog(
    records, record, grid, editable=False, policies=None, repository=None
):
    offer = record["data"]
    st.subheader(f"{offer['name']} · {grid['name']}")
    tariffs, information, components = st.tabs(("Prix", "Informations", "Composantes"))
    with information:
        st.dataframe(
            [
                {"Champ": label, "Valeur": value}
                for label, value in grid_information_fields(
                    record, grid, grid_labels(records)
                ).items()
            ],
            hide_index=True,
            width="stretch",
        )
    with tariffs:
        tariff_table(
            price_records(offer, grid), key=f"library-{grid['id']}", compact=True
        )
        if repository and grid_mode(offer, grid) == "Indexée":
            with st.expander("Historique des prix"):
                indexed_price_history(grid, repository.history(record["id"]))
    with components:
        if grid.get("gross_margin_basis"):
            st.markdown("**Marge brute enregistrée**", help=GROSS_MARGIN_HELP)
            a, b = st.columns(2)
            volume = a.number_input(
                "Consommation du profil (MWh/an)",
                min_value=0.0,
                value=4.2,
                key=f"gross-volume-{grid['id']}",
            )
            share = b.number_input(
                "Part heures creuses (%)",
                min_value=0.0,
                max_value=100.0,
                value=40.0,
                key=f"gross-share-{grid['id']}",
            )
            st.dataframe(
                [
                    {
                        "Option": row["option"],
                        "Puissance / zone": row["dimension"],
                        "Marge brute (€/PDL/an)": float(gross["margin"]),
                        "Taux (%)": float(gross["rate"])
                        if gross["rate"] is not None
                        else None,
                    }
                    for row in tariff_rows(grid)
                    if (gross := stored_gross_margin(grid, row, volume, share))
                    is not None
                ],
                hide_index=True,
            )
        if editable and st.button(
            "Modifier les composantes",
            icon=":material/edit:",
            key=f"edit-components-{grid['id']}",
        ):
            close_grid_dialog()
            set_action("edit", str(record["id"]), grid["id"])
            st.rerun()
        overview = []
        for row in tariff_rows(grid):
            if costs := line_costs(grid, row, 0, {}):
                for group in ("fixed", "variable"):
                    labels = (
                        FIXED if group == "fixed" else VARIABLE[family(offer["fluid"])]
                    )
                    overview.extend(
                        {
                            "Option / puissance": f"{row['option']} · {row['dimension']}",
                            "Composante": labels.get(key, key),
                            "Montant": value,
                            "Unité": "€/an" if group == "fixed" else "€/MWh",
                        }
                        for key, value in costs[group].items()
                        if key != "cre"
                        and (
                            family(offer["fluid"]) != "Gaz"
                            or key not in ("fixed_network", "network")
                        )
                    )
                shared = shared_prices(
                    grid.get("shared_costs", {}), row["dimension"], row["option"]
                )
                if row["option"] in ("T1", "T2"):
                    gas_network = {
                        "atrt": ("ATRT variable", "€/kWh"),
                        "atrt_fixed": ("ATRT fixe", "€/an"),
                        "atrd_fixed": ("ATRD fixe", "€/an"),
                        "atrd_variable": ("ATRD variable", "€/MWh"),
                    }
                    overview.extend(
                        {
                            "Option / puissance": f"{row['option']} · {row['dimension']}",
                            "Composante": label,
                            "Montant": shared[key],
                            "Unité": unit,
                        }
                        for key, (label, unit) in gas_network.items()
                        if key in shared
                    )
        if overview:
            for component in overview:
                component["Montant"] = formatted_price(
                    component["Montant"], component["Unité"]
                )
            st.dataframe(overview, hide_index=True, width="stretch")
        else:
            st.caption("Aucune composante renseignée.")

        economic_rows = [
            row
            for row in tariff_rows(grid)
            if complete_prices(row, "htt")
            and grid.get("components", {}).get(f"{row['option']} · {row['dimension']}")
        ]
        if economic_rows:
            st.subheader("Coût de revient et prix plancher")
            a, b, c = st.columns(3)
            row = economic_rows[
                a.selectbox(
                    "Ligne tarifaire",
                    range(len(economic_rows)),
                    format_func=lambda i: (
                        f"{economic_rows[i]['option']} · {economic_rows[i]['dimension']}"
                    ),
                )
            ]
            volume = b.number_input(
                "Consommation (MWh/an)", min_value=0.0, value=4.2, step=0.1
            )
            if row["option"] == "HP/HC":
                share = c.number_input("Part HC (%)", 0.0, 100.0, 40.0)
                atrt = None
            elif row["option"] in ("T1", "T2"):
                share = 0
                atrt = c.text_input(
                    "ATRT pondéré du profil (€/MWh)",
                    placeholder="Sinon, barème de la zone",
                )
            else:
                share, atrt = 0, None
            try:
                costs = line_costs(grid, row, share, {}, atrt_weighted=atrt)
                current = (policies or {}).get(family(offer["fluid"])) or {}
                amounts = annual_economics(
                    row,
                    volume,
                    share,
                    costs,
                    grid.get("ttc_policy"),
                    current.get("data", {}).get("formulas"),
                )
                try:
                    direct = (
                        stored_gross_margin(grid, row, volume, share)
                        if atrt is None
                        else None
                    ) or gross_pdl(row, volume, share, costs, grid.get("ttc_policy"))
                except ValueError as exc:
                    st.caption(f"Marge brute indisponible · {exc}")
                else:
                    st.caption("Marge brute et taux", help=GROSS_MARGIN_HELP)
                    gross_column, rate_column = st.columns(2)
                    gross_column.metric(
                        "Marge brute annuelle par PDL", f"{direct['margin']:.2f} €"
                    )
                    rate_column.metric(
                        "Taux de marge brute",
                        f"{direct['rate']:.2f} %"
                        if direct["rate"] is not None
                        else "—",
                    )
                if complete_prices(row, "ttc"):
                    amounts["ttc"] = annual_bill(
                        volume,
                        share,
                        row["abo_ttc"],
                        row["energy_ttc"],
                        row.get("hc_ttc"),
                    )[2]
                if (policy := grid.get("ttc_policy")) and complete_prices(row, "ttc"):
                    amounts["vat"], amounts["levies"] = annual_taxes(
                        row, volume, share, policy
                    )
            except ValueError as exc:
                st.error(str(exc))
            else:
                metrics = (
                    ("Coûts fixes (€/an)", "fixed"),
                    ("Coût variable total (€/MWh)", "variable"),
                    ("Coût total (€/an)", "cost"),
                    ("Prix plancher (€/MWh)", "floor"),
                    ("Facture HTT (€/an)", "revenue"),
                    ("Marge (€/an)", "margin"),
                    ("Dont marge fixe (€/an)", "fixed_margin"),
                    ("Taxes avant TVA (€/an)", "levies"),
                    ("TVA (€/an)", "vat"),
                    ("Facture TTC (€/an)", "ttc"),
                )
                st.dataframe(
                    [
                        {
                            "Indicateur": label,
                            "Valeur": round(float(amounts[key]), 4)
                            if amounts[key] is not None
                            else None,
                        }
                        for label, key in metrics
                        if key in amounts
                    ],
                    hide_index=True,
                    width="stretch",
                )


def catalogue(repository, records, policy):
    create, export, _ = st.columns((1, 1, 5))
    with create:
        st.button(
            "Nouvelle offre",
            icon=":material/add:",
            type="primary",
            on_click=set_action,
            args=("new-offer",),
        )
    with export:
        export_menu(catalogue_export(records), "offres", "Offres et grilles")
    action, target_offer, target_grid = st.session_state.get(
        "catalogue_action", (None, None, None)
    )
    if action == "new-offer":
        with st.container(border=True):
            st.subheader("Nouvelle offre")
            st.button("Fermer", on_click=close_action)
            offer_form(repository)
    if not records:
        st.info("Aucune offre enregistrée.")
        return
    order = {status: index for index, status in enumerate((*STATUSES, "Sans grille"))}
    fields = {
        "Offre": lambda item: item[0]["data"]["name"].casefold(),
        "Fluide": lambda item: item[0]["data"]["fluid"].casefold(),
        "Tarif": lambda item: offer_modes(item[0]["data"]).casefold(),
        "Durée": lambda item: item[0]["data"]["months"],
        "Fin": lambda item: item[2],
        "Statut": lambda item: order[item[1]],
        "Grilles¹": lambda item: tuple(
            sum(grid["status"] == status for grid in item[0]["data"]["grids"])
            for status in STATUSES[:2]
        ),
    }
    cards = sortable_rows(
        [(record, *offer_status(record["data"])) for record in records],
        fields,
        (2.3, 1.15, 0.85, 0.85, 1.05, 1.85, 1, 1.65),
        "sort-offers",
        lambda item: tuple(
            fields[key](item) for key in ("Statut", "Fluide", "Tarif", "Offre")
        ),
    )
    st.caption("¹ Grilles commercialisées / portefeuille")
    for record, current_status, end in cards:
        offer = record["data"]
        offer_id = str(record["id"])
        counts = {
            status: sum(grid["status"] == status for grid in offer["grids"])
            for status in STATUSES[:2]
        }
        selected = st.session_state.get("selected-offer-card") == offer_id
        highlight = "selected-" if selected else ""
        with st.container(border=True, key=f"offer-card-{highlight}{offer_id}"):
            name, fluid, mode, duration, end_col, status, numbers, actions = st.columns(
                (2.3, 1.15, 0.85, 0.85, 1.05, 1.85, 1, 1.65),
                vertical_alignment="center",
            )
            name.markdown(
                f"**{offer['name']}**" + renewal_badge(offer.get("renewal_only"))
            )
            fluid.markdown(fluid_badge(offer["fluid"]))
            mode.write(offer_modes(offer))
            duration.write(f"{offer['months']} mois")
            end_col.markdown(end_date_text(end))
            status.markdown(f":{STATUS_COLORS[current_status]}-badge[{current_status}]")
            numbers.write(f"{counts[STATUSES[0]]} / {counts[STATUSES[1]]}")
            with actions:
                row_action_buttons(record)
            st.button(
                f"Sélectionner {offer['name']}",
                key=f"select-offer-{offer_id}",
                on_click=lambda value=offer_id: st.session_state.update(
                    {
                        "selected-offer-card": None
                        if st.session_state.get("selected-offer-card") == value
                        else value
                    }
                ),
            )
        if selected:
            st.caption(
                f"{offer['code']} · {offer.get('market', '—')} · {offer['client']} · {offer['supplier']} · GRD {offer['grd']}"
            )
            if offer["grids"]:
                for grid in sorted_grids(offer["grids"]):
                    if st.button(
                        f"{grid['name']} · {grid['status']} · {display_date(grid['start'])} au {display_date(grid['end'])}",
                        key=f"offer-grid-{grid['id']}",
                        width="stretch",
                    ):
                        offer_grid_dialog(
                            records,
                            record,
                            grid,
                            policies=policy,
                            repository=repository,
                        )
            else:
                st.caption("Aucune grille enregistrée.")
        if (
            target_offer == offer_id
            and not target_grid
            and action in ("edit", "clone", "delete")
        ):
            catalogue_forms(repository, record, action, policy)


def grid_comparator(records):
    entries = {
        grid["id"]: {"offer": item["data"], "grid": grid}
        for item in records
        for grid in sorted_grids(item["data"]["grids"])
    }
    if len(entries) < 2:
        st.info("Créez au moins deux grilles pour les comparer.")
        return

    def label(key):
        entry = entries[key]
        return f"{entry['offer']['name']} · {entry['offer']['code']} · {entry['grid']['name']} · {display_date(entry['grid']['start'])}"

    left, right = st.columns(2)
    with left:
        before = st.selectbox("Grille de référence", list(entries), format_func=label)
    with right:
        after = st.selectbox(
            "Grille à comparer",
            [key for key in entries if key != before],
            format_func=label,
        )
    show_differences(entries[before], entries[after])


FILTER_FIELDS = {
    "search": "Recherche",
    "day": "Commercialisée le",
    "fluid": "Fluide",
    "client": "Clientèle",
    "option": "Option",
    "status": "Statut",
    "mode": "Tarification",
    "dimensions": "Puissances / zones",
}


def filter_key(prefix, field):
    base = f"{prefix}-{field}"
    version = st.session_state.get(f"{base}-version", 0)
    return f"{base}-{version}" if version else base


def clear_grid_filter(prefix, field):
    version_key = f"{prefix}-{field}-version"
    st.session_state[version_key] = st.session_state.get(version_key, 0) + 1
    close_grid_dialog()


def active_grid_filters(prefix):
    active = [
        (field, label, st.session_state[filter_key(prefix, field)])
        for field, label in FILTER_FIELDS.items()
        if st.session_state.get(filter_key(prefix, field))
    ]
    if active:
        with st.container(horizontal=True, key=f"{prefix}-active-filters"):
            for field, label, value in active:
                match value:
                    case list():
                        value = ", ".join(value)
                    case date():
                        value = value.strftime("%d/%m/%Y")
                st.button(
                    f"{label} · {value}",
                    icon=":material/close:",
                    help=f"Retirer le filtre {label.lower()}",
                    key=f"clear-{prefix}-{field}",
                    on_click=clear_grid_filter,
                    args=(prefix, field),
                )


def grid_filters(records, prefix="batch"):
    a, b, c = st.columns(3)
    with a:
        search = st.text_input(
            "Nom, identifiant ou fournisseur", key=filter_key(prefix, "search")
        )
        day = st.date_input(
            "Commercialisée à la date du", None, key=filter_key(prefix, "day")
        )
    with b:
        fluid = st.multiselect("Fluide", fluids(), key=filter_key(prefix, "fluid"))
        client = st.multiselect("Clientèle", CLIENTS, key=filter_key(prefix, "client"))
    with c:
        option = st.multiselect(
            "Option",
            list(
                dict.fromkeys(opt for fluid in fluids() for opt in fluid_options(fluid))
            ),
            key=filter_key(prefix, "option"),
        )
        status = st.multiselect("Statut", STATUSES, key=filter_key(prefix, "status"))
    tariff, power = st.columns(2)
    with tariff:
        mode = st.multiselect("Tarification", MODES, key=filter_key(prefix, "mode"))
    with power:
        available_dimensions = {
            row["dimension"]
            for item in records
            if not fluid or item["data"]["fluid"] in fluid
            for grid in item["data"]["grids"]
            for row in tariff_rows(grid)
            if not option or row["option"] in option
        }
        dimensions = st.multiselect(
            "Puissances / zones",
            sorted(
                available_dimensions,
                key=lambda value: (
                    value.startswith("Z"),
                    int(value.removeprefix("Z")),
                ),
            ),
            format_func=lambda value: (
                value if value.startswith("Z") else f"{value} kVA"
            ),
            key=filter_key(prefix, "dimensions"),
        )
    matches = {
        grid["id"]: (record, grid)
        for record in records
        for grid in record["data"]["grids"]
        if matching(
            record["data"],
            grid,
            search,
            fluid,
            client,
            mode,
            option,
            status,
            day.isoformat() if day else None,
            dimensions,
        )
    }
    return matches, option, dimensions


def filter_grids(repository, records):
    with st.expander("Filtres"):
        matches, option, dimensions = grid_filters(records)
        matches = {
            key: entry
            for key, entry in matches.items()
            if entry[1]["status"] != STATUSES[3]
        }
    selected = st.multiselect(
        "Grilles à modifier",
        ["all", *matches] if matches else [],
        format_func=lambda key: (
            "Toutes les grilles filtrées"
            if key == "all"
            else f"{matches[key][0]['data']['code']} · {matches[key][1]['name']}"
        ),
    )
    if "all" in selected:
        selected = list(matches)
    if selected:
        batch_form(repository, selected, matches, option, dimensions)
    count = len(matches)
    st.subheader(f"{count} grille{'s' if count != 1 else ''}")
    tariff_table(
        [
            row
            for record, grid in matches.values()
            for row in price_records(record["data"], grid)
            if target_row(
                {"option": row["Option"], "dimension": row["Puissance (kVA) / Zone"]},
                option,
                dimensions,
            )
        ],
        key="filtered",
    )


def batch_form(repository, selected, matches, option, dimensions):
    choices = {
        "Abonnement annuel": "€/an",
        "Prix du kWh": "€/kWh",
        "Composantes": "components",
        "Statut": "status",
        "Début de commercialisation": "start",
        "Fin de commercialisation": "end",
    }
    field = st.selectbox("Champ(s) à modifier", list(choices))
    operation = choices[field]
    units = operation if operation in ("€/an", "€/kWh") else None
    if units:
        modes = {
            "Variation en %": "variation",
            "Écart absolu (+/−)": "absolute_delta",
            "Remplacement par une valeur": "absolute_value",
        }
        operation = modes[st.radio("Mode de calcul", list(modes), horizontal=True)]
    items = {matches[key][0]["id"]: matches[key][0] for key in selected}
    revisions = [(key, matches[key][0]["revision"]) for key in sorted(selected)]
    signature = hashlib.sha256(
        repr((revisions, option, dimensions, field, operation)).encode()
    ).hexdigest()[:16]
    automatic = any(automatic_grid(matches[key][1]) for key in selected)
    with st.form(f"batch-{signature}"):
        fields = []
        if units:
            labels = {
                "variation": "Variation en %",
                "absolute_delta": f"Écart en {units}",
                "absolute_value": f"Nouvelle valeur en {units}",
            }
            value = st.text_input(labels[operation], "0")
            available = {
                name
                for key in selected
                for row in tariff_rows(matches[key][1])
                if target_row(row, option, dimensions)
                for name in price_fields(row["option"])
                if ((units == "€/an") == name.startswith("abo_"))
                and (not automatic or name.endswith("_htt"))
            }
            fields = st.multiselect(
                "Tarifs concernés",
                [name for name in PRICE_LABELS if name in available],
                format_func=PRICE_LABELS.__getitem__,
            )
            if automatic:
                st.caption(
                    "Le TTC des grilles calculées est recalculé à partir du HTT."
                )
        elif operation == "components":
            offered = {
                f"{group}:{key}": f"{label} · {'€/an' if group == 'fixed' else '€/MWh'}"
                for group, labels in (
                    ("fixed", FIXED),
                    (
                        "variable",
                        {
                            key: label
                            for options in VARIABLE.values()
                            for key, label in options.items()
                        },
                    ),
                )
                for key, label in labels.items()
                if key not in ("fixed_network", "network", "capacity")
            }
            selected_cost = st.selectbox(
                "Composante", list(offered), format_func=offered.__getitem__
            )
            value = st.text_input("Nouvelle valeur")
        elif operation == "status":
            value = st.selectbox("Nouveau statut", STATUSES[:3])
        else:
            day = st.date_input(
                "Nouvelle date",
                paris_today() if operation == "start" else None,
                format="DD/MM/YYYY",
            )
            value = day.isoformat() if day else None
        preview = st.form_submit_button("Prévisualiser", type="primary")
    if preview:
        st.session_state.pop("batch-preview", None)
        try:
            if units and not fields:
                raise ValueError("Sélectionnez les tarifs concernés.")
            changes, differences = [], []

            for record in items.values():
                before = record["data"]
                if operation == "components":
                    group, code = selected_cost.split(":")
                    data = deepcopy(before)
                    amount = format(decimal_value(value), "f")
                    for grid in data["grids"]:
                        if grid["id"] not in selected or (
                            group == "variable"
                            and code not in VARIABLE[family(data["fluid"])]
                        ):
                            continue
                        for row in tariff_rows(grid):
                            if target_row(row, option, dimensions):
                                line = f"{row['option']} · {row['dimension']}"
                                components = grid.setdefault(
                                    "components", {}
                                ).setdefault(
                                    line, {"fixed": {}, "variable": {}, "taxes": {}}
                                )
                                consolidate_origins(components)
                                components[group][code] = amount
                                if grid.get("cost_pricing") and grid.get("ttc_policy"):
                                    shared = shared_prices(
                                        grid.get("shared_costs", {}),
                                        row["dimension"],
                                        row["option"],
                                    )
                                    variable = dict(components["variable"])
                                    if "capacity" in shared:
                                        variable["capacity"] = shared["capacity"]
                                    tariff = calculated_row(
                                        from_costs(
                                            row["option"],
                                            row["dimension"],
                                            components["fixed"],
                                            variable,
                                            grid.get("target_margin") or "0",
                                            grid["ttc_policy"],
                                            shared,
                                        ),
                                        grid["ttc_policy"],
                                    )
                                    matching = next(
                                        item
                                        for item in grid["rows"]
                                        if item["option"] == row["option"]
                                        and item["dimension"] == row["dimension"]
                                    )
                                    matching.update(tariff)
                else:
                    data = apply_tariff_batch(
                        before,
                        set(selected),
                        operation,
                        value,
                        fields,
                        option,
                        dimensions,
                    )
                if data != before:
                    changes.append(
                        Change(
                            str(record["id"]),
                            record["revision"],
                            data,
                            "Modification groupée de grilles"
                            if operation != "status"
                            else "Transition de statut",
                        )
                    )
                    for old, new in zip(before["grids"], data["grids"]):
                        if old != new:
                            differences.extend(
                                {
                                    "Offre": before["code"],
                                    "Grille": old["name"],
                                    **entry,
                                }
                                for entry in compare_grids(
                                    {"offer": before, "grid": old},
                                    {"offer": data, "grid": new},
                                )
                            )
            if not changes:
                raise ValueError("Les valeurs sont déjà identiques sur la sélection.")
            st.session_state["batch-preview"] = (signature, changes, differences)
        except ValueError as exc:
            st.error(str(exc))
    saved = st.session_state.get("batch-preview")
    if saved and saved[0] == signature:
        _, changes, differences = saved
        st.subheader("Aperçu des changements")
        styled = (
            pd.DataFrame(differences)
            .style.set_properties(subset=["Avant"], color="#ffc0c6")
            .set_properties(subset=["Après"], color="#86f2ce", font_weight="bold")
        )
        st.dataframe(styled, hide_index=True, width="stretch")
        if st.button("Appliquer les changements prévisualisés", type="primary"):

            def save():
                repository.save(*changes)
                st.session_state.pop("batch-preview", None)

            persist(save)


def history(repository, offer_id=None):
    events = repository.history()
    if not events:
        st.info("Le journal s’alimente à chaque enregistrement.")
        return
    offers = {
        str(event["offer_id"]): event["data"]["name"] for event in reversed(events)
    }
    selected = offer_id or st.selectbox(
        "Offre à consulter",
        list(offers),
        format_func=offers.__getitem__,
        key="history_offer",
    )
    versions = {
        event["event_id"]: event
        for event in events
        if str(event["offer_id"]) == selected
    }
    if not versions:
        st.info("Aucune révision enregistrée pour cette offre.")
        return
    view = st.segmented_control(
        "Affichage du journal",
        ("Versions des grilles", "Journal des offres"),
        default="Versions des grilles",
    )
    if view == "Versions des grilles":
        version_page(list(versions.values()), next(iter(versions.values()))["data"])
        return
    event_id = st.selectbox(
        "Événement",
        list(versions),
        format_func=lambda key: (
            f"{versions[key]['happened_at'].astimezone(ZoneInfo('Europe/Paris')):%d/%m/%Y %H:%M:%S} · {versions[key]['action']} · r{versions[key]['revision']}"
        ),
    )
    offer = versions[event_id]["data"]
    st.write(
        f"{offer['code']} · {offer['name']} · {offer['fluid']} · {offer['client']} · {offer_modes(offer)}"
    )
    st.caption(f"{offer['supplier']} · GRD {offer['grd']} · {offer['months']} mois")
    tariff_table(
        [row for grid in offer["grids"] for row in price_records(offer, grid)],
        key=f"history-{event_id}",
    )


def offers_page(repository, workspace):
    records = repository.list()
    tab = st.segmented_control(
        "Section",
        (
            "Offres",
            "Grilles",
            "Comparateur de grilles",
            "Modifications de masse",
        ),
        default="Offres",
        label_visibility="collapsed",
    )
    policies = {
        fluid: next(iter(workspace.list(kind)), None)
        for fluid, kind in (("Électricité", "electric_ttc"), ("Gaz", "gas_ttc"))
    }
    if tab == "Grilles":
        grid_library(
            repository,
            records,
            policies,
            workspace.list("shared_cost"),
            {
                **{
                    fluid: component_defaults(workspace, fluid)
                    for fluid in ("Électricité", "Gaz")
                },
                "market_costs": workspace.list("market_costs"),
            },
        )
    elif tab == "Comparateur de grilles":
        grid_comparator(records)
    elif tab == "Modifications de masse":
        filter_grids(repository, records)
    else:
        if records and not workspace.list("demo"):
            with st.popover("Données de test"):
                st.caption("Ajoute cinq offres fictives à ce registre.")
                if st.button("Ajouter les offres de test", type="primary"):
                    persist(
                        lambda: seed_catalogue(repository.connect, only_empty=False)
                    )
        catalogue(repository, records, policies)


def read_only_offers(repository):
    records = repository.list()
    section = st.segmented_control(
        "Section", ("Offres", "Grilles", "Comparateur de grilles"), default="Offres"
    )
    if section == "Comparateur de grilles":
        grid_comparator(records)
    elif section == "Grilles":
        rows = catalogue_export(
            records,
            {
                grid["id"]: (record, grid)
                for record in records
                for grid in record["data"]["grids"]
            },
        )
        st.dataframe(
            rows,
            hide_index=True,
            column_config=tariff_column_config(PRICE_LABELS.values()),
        )
    else:
        st.dataframe(catalogue_export(records), hide_index=True)


def main():
    apply_theme()
    dsn = os.environ.get("DATABASE_URL")
    repository = PostgresOffers(dsn)
    profiles = PostgresProfiles(repository.connect)
    workspace = Workspace(repository.connect)

    @st.fragment(run_every="60s")
    def check_indices():
        try:
            actor = write_actor(workspace)
            if actor["role"] not in ("admin", "pricing"):
                return
            reports = apply_indexation(repository, workspace)
        except (ValueError, psycopg.Error):
            return
        if changed := [row for row in reports if row["État"] == "Appliqué"]:
            st.session_state["notice"] = (
                f"{len(changed)} grille(s) indexée(s) automatiquement."
            )
            st.rerun(scope="app")
        if reports:
            with st.expander("Indexation à vérifier"):
                st.dataframe(reports, hide_index=True)

    def page(title, path, icon, handler, default=False):
        def render():
            st.title(title)
            if os.environ.get("PRICING_DEMO") == "1":
                st.info("Mode démonstration · offres, grilles et profils fictifs.")
            if notice := st.session_state.pop("notice", None):
                st.success(notice)
            if not dsn:
                st.info("Configurez DATABASE_URL pour ouvrir le registre.")
                return
            try:
                if (
                    path == "offres"
                    and st.session_state["_pricing_actor"]["role"] == "base"
                ):
                    read_only_offers(repository)
                    return
                stored = next(iter(workspace.list("catalogue")), None)
                if not stored and not workspace.list("demo"):
                    configure_catalogue(DEFAULT_CATALOGUE)
                    seed_catalogue(repository.connect)
                configure_catalogue(stored["data"] if stored else DEFAULT_CATALOGUE)
                if (
                    os.environ.get("PRICING_DEMO") != "1"
                    and "Électricité" in fluids()
                    and not workspace.get("import", "electric-renewal-offers-v48")
                ):
                    repository.install_renewal_offers()
                if path != "comptes" and not any(
                    item["id"] == "market-history-v39"
                    for item in workspace.list("import")
                ):
                    with (Path(__file__).parent / "data" / "market_history.json").open(
                        encoding="utf-8"
                    ) as file:
                        workspace.import_market_history(json.load(file))
                if path == "analyses" and not workspace.get(
                    "demo", "profitability-v51"
                ):
                    complete_profitability_examples(repository.connect)
                if path in ("synthese", "offres", "marche", "analyses", "simulateurs"):
                    check_indices()
                handler(stored)
            except psycopg.errors.UndefinedTable:
                st.error(
                    "Appliquez schema_v3.sql. Pour une première installation, appliquez d’abord schema.sql et schema_v2.sql."
                )
            except psycopg.Error as exc:
                logger.error("Lecture PostgreSQL impossible (%s)", type(exc).__name__)
                st.error(
                    "Le registre est indisponible. Vérifiez la connexion PostgreSQL."
                )

        return st.Page(
            render,
            title=title,
            icon=f":material/{icon}:",
            url_path=path,
            default=default,
        )

    if not dsn:
        st.info("Configurez DATABASE_URL pour ouvrir le registre.")
        return
    try:
        actor = current_actor(workspace)
    except (psycopg.Error, ValueError):
        st.error("Le service de connexion est indisponible.")
        return
    st.session_state["_pricing_actor"] = actor
    if not actor:
        return
    check_session(workspace)
    if actor["role"] == "base":
        st.navigation(
            [
                page(
                    "Offres & grilles",
                    "offres",
                    "table_rows",
                    lambda _: read_only_offers(repository),
                    True,
                )
            ]
        ).run()
        return

    selected = st.navigation(
        {
            "Pilotage": [
                page(
                    "Synthèse B2C",
                    "synthese",
                    "space_dashboard",
                    lambda _: executive(repository.list(), workspace, profiles.list()),
                    True,
                ),
                page(
                    "Offres & grilles",
                    "offres",
                    "table_rows",
                    lambda _: offers_page(repository, workspace),
                ),
            ],
            "Pricing": [
                page(
                    "Simulateurs",
                    "simulateurs",
                    "calculate",
                    lambda _: simulators_page(
                        repository.list(),
                        profiles.list(),
                        workspace,
                        persist,
                        repository,
                    ),
                ),
                page(
                    "Analyses & Positionnement",
                    "analyses",
                    "monitoring",
                    lambda _: analyses_page(
                        repository.list(), workspace, grid_comparator, profiles.list()
                    ),
                ),
                page(
                    "Marché et composantes",
                    "marche",
                    "calendar_month",
                    lambda _: market_page(workspace, persist, repository.list()),
                ),
            ],
            "Configuration": [
                page(
                    "Paramètres",
                    "parametres",
                    "tune",
                    lambda stored: settings_page(
                        workspace, stored, profiles, repository.list(), persist
                    ),
                ),
                *(
                    [
                        page(
                            "Gestion des comptes",
                            "comptes",
                            "manage_accounts",
                            lambda _: manage_accounts(workspace, persist),
                        )
                    ]
                    if actor["role"] == "admin"
                    else []
                ),
            ],
        },
        expanded=True,
    )
    st.sidebar.caption("Énergie Pricing · V5.7")
    selected.run()


if __name__ == "__main__":
    main()
