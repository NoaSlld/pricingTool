"""Écrans de simulation et de saisie des composantes."""

from decimal import Decimal

import streamlit as st

from advanced import (
    FIXED,
    PRESETS,
    TAXES,
    VARIABLE,
    distributed_churn,
    estimate,
    reverse_prices,
)
from calculator import calculator_page
from domain import family, tariff_rows
from management_costs import LABELS, consolidate_origins, line_costs
from market import numeric
from npv_ui import npv_page
from pricing import annual_bill, complete_prices
from simulator import simulator
from ttc import SOLD_HTT, policy_taxes, sold_policy
from ui_v2 import euro


def grid_entries(records):
    return {
        grid["id"]: (item, grid)
        for item in records
        for grid in item["data"]["grids"]
        if grid["status"] != "Brouillon"
    }


def entry_label(entry):
    item, grid = entry
    return f"{item['data']['name']} · {grid['name']} · {grid['start']}"


def row_key(row):
    return f"{row['option']} · {row['dimension']}"


def select_tariff(records, key):
    entries = grid_entries(records)
    if not entries:
        st.info("Créez une grille dans Offres & grilles.")
        return None
    grid_id = st.selectbox(
        "Offre et grille",
        tuple(entries),
        format_func=lambda value: entry_label(entries[value]),
        key=f"{key}-grid",
    )
    item, grid = entries[grid_id]
    rows = {row_key(row): row for row in tariff_rows(grid)}
    selected = st.selectbox(
        "Option et puissance / zone", tuple(rows), key=f"{key}-row-{grid_id}"
    )
    return item, grid, rows[selected]


def component_editor(records, save, persist):
    selected = select_tariff(records, "components")
    if selected is None:
        return
    item, grid, row = selected
    key = row_key(row)
    existing = consolidate_origins(
        {
            group: dict(values)
            for group, values in grid.get("components", {}).get(key, {}).items()
        }
    )
    fluid = family(item["data"]["fluid"])
    st.caption(
        "Saisissez 0 lorsqu’une composante ne s’applique pas. La TVA et les coûts fixes communs se règlent dans Paramètres."
    )
    blocked = {
        "fixed": {"fixed_network"} if fluid == "Électricité" else set(),
        "variable": {"network", "capacity"} if fluid == "Électricité" else set(),
        "taxes": {"unit_tax", "fixed_tax"} if fluid == "Électricité" else {"unit_tax"},
    }
    blocked["fixed"].update(LABELS)
    blocked["taxes"].update(("vat_fixed", "vat_energy"))
    st.caption(
        "Le TURPE, la CTA, l’accise et la capacité sont repris des barèmes communs associés à la grille."
    )
    with st.form(f"components-{grid['id']}-{item['revision']}-{key}"):
        panels = st.columns(3)
        values = {}
        for panel, (group, labels, title) in zip(
            panels,
            (
                ("fixed", FIXED, "Coûts fixes · €/an"),
                ("variable", VARIABLE[fluid], "Coûts variables · €/MWh"),
                ("taxes", TAXES, "Taxes et TVA"),
            ),
        ):
            with panel:
                st.markdown(f"**{title}**")
                values[group] = {
                    field: st.text_input(
                        ("TURPE fixe" if fluid == "Électricité" else "ATRT / ATRD fixe")
                        if field == "fixed_network"
                        else label,
                        existing.get(group, {}).get(
                            field, PRESETS.get(field, "") if group == "fixed" else ""
                        ),
                        key=f"component-{grid['id']}-{item['revision']}-{key}-{group}-{field}",
                    )
                    for field, label in labels.items()
                    if field not in blocked[group]
                }
        if st.form_submit_button("Enregistrer les composantes", type="primary"):

            def commit():
                data = {
                    group: {
                        field: numeric(
                            value,
                            field,
                            -1_000_000 if group != "taxes" else 0,
                            100 if field.startswith("vat_") else 1_000_000,
                        )
                        for field, value in fields.items()
                    }
                    for group, fields in values.items()
                }
                save(item, grid, key, data)

            persist(commit)


def matching_profiles(profiles, row, fluid):
    return {
        str(p["id"]): p["data"]
        for p in profiles
        if p["data"]["fluid"] == fluid
        and (p["data"]["option"], p["data"]["dimension"])
        == (row["option"], row["dimension"])
    }


def consumption(profiles, row, fluid, key):
    matching = matching_profiles(profiles, row, fluid)
    selected = st.selectbox(
        "Profil",
        (None, *matching),
        format_func=lambda value: (
            "Saisie libre" if value is None else matching[value]["name"]
        ),
        key=f"{key}-profile",
    )
    initial = matching.get(selected, {"volume": "4.5", "hc_share": "35"})
    a, b = st.columns(2)
    with a:
        volume = st.number_input(
            "Consommation (MWh/an)",
            min_value=0.0,
            max_value=1_000_000.0,
            value=float(initial["volume"]),
            key=f"{key}-volume-{selected}",
        )
    with b:
        share = (
            st.number_input(
                "Part HC (%)",
                0.0,
                100.0,
                float(initial["hc_share"]),
                key=f"{key}-share-{selected}",
            )
            if row["option"] == "HP/HC"
            else 0
        )
    return Decimal(str(volume)), Decimal(str(share))


def tax_sensitivity(records, profiles, fixed_costs, vat):
    selected = select_tariff(records, "tax")
    if selected is None:
        return
    item, grid, row = selected
    components = grid.get("components", {}).get(row_key(row))
    if not complete_prices(row, "htt") or not complete_prices(row, "ttc"):
        st.info("Renseignez les tarifs HTT et TTC de cette ligne pour la simuler.")
        return
    if not components:
        st.info(
            "Renseignez les composantes de cette ligne dans l’onglet Composantes d’Offres & grilles."
        )
        return
    key = f"tax-{grid['id']}-{row_key(row)}-{item['revision']}"
    volume, share = consumption(profiles, row, item["data"]["fluid"], key)
    model = family(item["data"]["fluid"])
    policy = grid.get("ttc_policy")
    components = line_costs(grid, row, share, fixed_costs[model])
    if not policy:
        policy = sold_policy(model, vat[model])
        taxes_for_line = components["taxes"]
        if (
            model == "Électricité"
            and not {"fixed_tax", "unit_tax"} <= taxes_for_line.keys()
        ):
            st.info("Renseignez la CTA et l’accise pour cette grille.")
            return
        policy["allow_tax_inputs"] = True
        policy["values"].update(
            {
                "cta": taxes_for_line.get("fixed_tax", "0"),
                "excise": taxes_for_line.get("unit_tax", "0"),
                **{
                    field: taxes_for_line[field]
                    for field in ("vat_fixed", "vat_energy")
                    if field in taxes_for_line
                },
            }
        )
    else:
        st.caption(
            "Le calcul de départ utilise les règles enregistrées avec la grille."
        )
    starting_taxes = policy_taxes(policy, row)
    st.caption(
        "La facture de départ est reconstruite à partir des prix HTT et des taxes saisies. L’écart potentiellement absorbé par le fournisseur modifie la marge."
    )
    fields = {
        field: label
        for field, label in TAXES.items()
        if model != "Gaz" or policy.get("basis") != SOLD_HTT or field.startswith("vat_")
    }
    columns = st.columns(len(fields))
    taxes = dict(starting_taxes)
    for column, (field, label) in zip(columns, fields.items()):
        with column:
            value = st.number_input(
                label,
                min_value=0.0,
                max_value=100.0 if field.startswith("vat_") else 1_000_000.0,
                value=float(starting_taxes[field]),
                key=f"{key}-{field}",
            )
            taxes[field] = Decimal(str(value))
    pass_through = st.slider(
        "Part de la variation TTC répercutée au client (%)", 0, 100, 100
    )
    try:
        before, margin = estimate(row, volume, share, components, policy=policy)
        after, changed = estimate(
            row, volume, share, components, taxes, pass_through, policy=policy
        )
    except ValueError as exc:
        st.warning(str(exc))
        return
    a, b, c = st.columns(3)
    a.metric(
        "Facture TTC simulée / an",
        euro(after),
        euro(after - before),
        border=True,
        delta_color="off",
    )
    b.metric("Marge initiale / an", euro(margin), border=True)
    c.metric("Marge simulée / an", euro(changed), euro(changed - margin), border=True)
    _, _, stored = annual_bill(
        volume, share, row["abo_ttc"], row["energy_ttc"], row.get("hc_ttc")
    )
    if abs(stored - before) > Decimal("0.01"):
        st.warning(
            f"La facture reconstruite ({euro(before)}) diffère du TTC de la grille ({euro(stored)}). Vérifiez les composantes et les assiettes saisies."
        )


def reverse_ui(profiles):
    choices = {
        str(item["id"]): item["data"]
        for item in profiles
        if item["data"]["option"] != "HSC"
    }
    key = st.selectbox(
        "Profil",
        (None, *choices),
        format_func=lambda value: (
            "Saisie libre" if value is None else choices[value]["name"]
        ),
    )
    profile = choices.get(key, {"volume": "4.5", "hc_share": "35", "option": "Base"})
    inputs = st.columns(3)
    with inputs[0]:
        option = st.selectbox(
            "Structure tarifaire",
            tuple(dict.fromkeys(("Base", "HP/HC", profile["option"]))),
            index=0
            if profile["option"] == "Base"
            else 1
            if profile["option"] == "HP/HC"
            else 2,
            key=f"reverse-structure-{key}",
        )
    double = option == "HP/HC"
    with inputs[1]:
        monthly = st.number_input(
            "Facture cible (€/mois)", 0.0, 1_000_000.0, 90.0, format="%.2f"
        )
    with inputs[2]:
        volume = st.number_input(
            "Consommation (MWh/an)",
            0.0,
            1_000_000.0,
            float(profile["volume"]),
            key=f"reverse-volume-{key}",
        )
    share = (
        st.number_input(
            "Part HC (%)",
            0.0,
            100.0,
            float(profile["hc_share"]),
            key=f"reverse-share-{key}",
        )
        if double
        else 0.0
    )
    st.caption("Aucune taxe comptabilisée.")

    modes = {
        "Ajuster les deux": "split",
        "Fixer le prix du kWh": "unit",
        "Fixer l’abonnement": "fixed",
    }
    mode = modes[st.radio("Calculer les prix", list(modes), horizontal=True)]
    a, b, c = st.columns(3)
    subscription, hp, hc, allocation = 0, 0, None, 20
    with a:
        if mode == "fixed":
            subscription = st.number_input(
                "Abonnement retenu (€/an)",
                0.0,
                12_000_000.0,
                120.0,
                step=1.0,
                format="%.0f",
            )
        elif mode == "split":
            allocation = st.slider(
                "Part du budget restant affectée à l’abonnement (%)", 0, 100, 20
            )
    with b:
        if mode == "unit":
            hp = st.number_input(
                "Prix retenu (€/kWh HP ou Base)",
                0.0,
                12_000_000.0,
                0.20,
                step=0.001,
                format="%.4f",
            )
        elif double:
            st.caption("Le prix HP est calculé dans les résultats.")
    with c:
        if double:
            hc = st.number_input(
                "Prix HC retenu (€/kWh)",
                0.0,
                12_000_000.0,
                0.15,
                step=0.001,
                format="%.4f",
            )

    st.caption(
        "La marge est une réserve annuelle incluse dans la facture cible. L’abonnement et l’énergie se partagent le budget restant."
    )
    margin = st.slider("Marge cible (€/an)", 0, 400, 0)
    a, b, c = st.columns(3)
    c.metric("Marge annuelle réservée", euro(margin), border=True)
    try:
        fixed, unit = reverse_prices(
            monthly, volume, share, margin, mode, subscription, hp, hc, allocation
        )
    except ValueError as exc:
        a.metric("Prix du kWh", "—", border=True)
        b.metric("Abonnement annuel", "—", border=True)
        st.warning(str(exc))
        return

    def floor(value, precision):
        return value.quantize(Decimal(precision), rounding="ROUND_FLOOR")

    a.metric(
        ("Prix HP" if double else "Prix du kWh")
        + (
            " retenu"
            if mode == "unit"
            else " maximal"
            if mode == "fixed"
            else " calculé"
        ),
        "—" if unit is None else f"{floor(unit, '.0001'):f} €/kWh".replace(".", ","),
        border=True,
    )
    if double:
        a.caption(f"HC · {hc:.4f} €/kWh".replace(".", ","))
    b.metric(
        "Abonnement annuel"
        + (
            " maximal"
            if mode == "unit"
            else " retenu"
            if mode == "fixed"
            else " calculé"
        ),
        f"{floor(fixed, '1'):f} €",
        border=True,
    )
    if unit is None:
        st.info(
            "Le budget ne détermine aucun prix unitaire pour une tranche à consommation nulle."
        )


def price_churn_ui():
    st.caption(
        "Le nouveau tarif s’applique dès le début. Les départs se répartissent uniformément sur la période choisie."
    )
    a, b, c = st.columns(3)
    with a:
        clients = st.number_input("Clients au départ", 0, 10_000_000, 10_000, step=1)
    with b:
        volume = st.number_input(
            "Consommation annuelle par client (MWh)", 0.0, 1_000_000.0, 4.5, step=0.1
        )
    with c:
        margin = st.number_input(
            "Marge actuelle (€/MWh)",
            -1_000_000.0,
            1_000_000.0,
            0.5,
            step=0.1,
            format="%.1f",
            help="Saisissez une marge brute ou nette cohérente en €/MWh. Le résultat conserve ce périmètre si la marge saisie intègre déjà les coûts correspondants. Les charges fixes ne sont pas recalculées séparément.",
        )
    a, b, c = st.columns(3)
    with a:
        subscription = st.number_input(
            "Abonnement actuel HTT (€/an)",
            0.0,
            1_000_000.0,
            120.0,
            step=1.0,
            format="%.0f",
        )
    with b:
        unit = st.number_input(
            "Prix actuel HTT (€/kWh)", 0.0, 1_000_000.0, 0.2, step=0.001, format="%.4f"
        )
    with c:
        churn = st.slider("Clients perdus (%)", 0, 100, 5)
    duration, cost = st.columns(2)
    months = duration.slider(
        "Répartition des départs (mois)",
        0,
        12,
        0,
        help="0 = départ immédiat. 3 = tous les départs répartis uniformément sur trois mois.",
    )
    costs = cost.number_input(
        "Variation du coût variable (€/MWh)", -1_000_000.0, 1_000_000.0, 0.0, step=0.5
    )
    changes = []
    for component, currency, precision in (
        ("Abonnement", "€/an", 0),
        ("Énergie", "€/kWh", 4),
    ):
        name, selector, amount = st.columns((1, 1, 2))
        name.markdown(f"**{component}**")
        mode = selector.selectbox(
            "Mode de variation", ("%", currency), key=f"churn-mode-{component}"
        )
        change = amount.number_input(
            f"Variation ({mode})",
            -1_000_000.0,
            1_000_000.0,
            0.0,
            step=1.0 if mode == "%" or not precision else 0.0001,
            format=f"%.{0 if mode == '%' else precision}f",
            key=f"churn-delta-{component}",
        )
        changes.extend((mode, change))
    try:
        result = distributed_churn(
            clients, volume, margin, subscription, unit, churn, *changes, months, costs
        )
    except ValueError as exc:
        st.warning(str(exc))
        return
    st.caption(
        f"Tarifs simulés · {result['subscription']:.0f} €/an · {result['unit']:.4f} €/kWh HTT"
    )
    a, b, c = st.columns(3)
    a.metric("Résultat initial à 12 mois", euro(result["baseline"]), border=True)
    b.metric(
        "Résultat simulé à 12 mois",
        euro(result["projected"]),
        euro(result["projected"] - result["baseline"]),
        border=True,
    )
    c.metric(
        "Clients à la fin de la période",
        f"{result['retained']:.1f}".replace(".", ","),
        border=True,
    )
    st.dataframe(
        [
            {"Effet": label, "Impact": euro(result[field])}
            for label, field in (
                ("Départs clients", "churn_effect"),
                ("Variation tarifaire", "price_effect"),
                ("Coûts variables", "cost_effect"),
            )
        ],
        hide_index=True,
        width="stretch",
    )


def simulators_page(records, profiles, workspace, persist, repository):
    npv, pivot, reverse, churn, calculator = st.tabs(
        (
            "NPV",
            "Pivot abonnement",
            "Reverse pricing",
            "Marge et churn",
            "Calculatrice TTC",
        )
    )
    with npv:
        npv_page(records, profiles, workspace, persist, repository)
    with pivot:
        simulator(records, profiles)
    with reverse:
        reverse_ui(profiles)
    with churn:
        price_churn_ui()
    with calculator:
        calculator_page(workspace)
