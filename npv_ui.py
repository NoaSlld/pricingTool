"""Simulateur compact de construction tarifaire et de NPV par canal."""

from copy import deepcopy
from decimal import Decimal

import pandas as pd
import streamlit as st

from advanced import FIXED, VARIABLE
from domain import decimal_value, family, paris_today, tariff_rows
from management_costs import fixed_defaults, fixed_for_option
from market import reference_records
from market_rates import rate_rows
from npv import channel_result, offer_costs
from repository import Change
from shared_costs import market_defaults, shared_prices, shared_snapshot
from tax_schedules import calculated_cta
from ttc import calculated_row, line_fta, standard_policy
from views import formatted_price, tariff_column_config

CHANNELS = (
    ("Tunnel de souscription", "56.80", "11"),
    ("Digital", "84.80", "3.3"),
    ("Calls", "10", "2"),
    ("Call In", "137.40", "67"),
    ("Lead Gen", "96", "17"),
)


def display_rows(items):
    return [
        {"Étape": label, "Valeur": formatted_price(value, label)}
        for label, value in items
    ]


def table_results(results):
    return [
        {
            key: round(float(value), 5) if isinstance(value, Decimal) else value
            for key, value in row.items()
        }
        for row in results
    ]


@st.dialog("Détail des calculs NPV", width="large")
def details(costs, fixed, variable, results):
    st.dataframe(display_rows(costs.items()), hide_index=True)
    for title, source in (
        ("Coûts fixes hors réseau (€/an)", fixed),
        ("Coûts variables hors réseau (€/MWh)", variable),
    ):
        st.markdown(f"**{title}**")
        st.dataframe(
            display_rows(
                (
                    f"{key} ({'€/an' if title.startswith('Coûts fixes') else '€/MWh'})",
                    value,
                )
                for key, value in source.items()
            ),
            hide_index=True,
        )
    st.markdown("**Survie et valeur par canal**")
    st.caption(
        "Les rétentions A2 et A3 sont conditionnelles à l’année précédente. La NPV applique la formule fournie sans taux d’actualisation."
    )
    st.dataframe(
        table_results(results),
        hide_index=True,
        column_config=tariff_column_config({label for row in results for label in row}),
    )


CHANNEL_HELP = {
    "name": "Nom du canal d’acquisition.",
    "cac": "Coût d’acquisition par point de livraison, en euros.",
    "weight": "Poids d’acquisition. La répartition est normalisée sur les canaux calculables.",
    "target": "Écart cible du prix variable de vente par rapport à la référence, en pourcentage.",
    "r1": "Pourcentage de clients retenus à la fin de l’année 1.",
    "r2": "Pourcentage des clients présents fin année 1 qui restent à la fin de l’année 2.",
    "r3": "Pourcentage des clients présents fin année 2 qui restent à la fin de l’année 3.",
    "churn": "Pourcentage annuel de départs des clients après l’année 3.",
    "lever": "Pourcentage d’amélioration de la marge appliqué à la valeur de long terme.",
}


def simulation_amount(container, label, value, key):
    raw = container.text_input(
        label,
        value=format(decimal_value(value).normalize(), "f")
        if value not in ("", None)
        else "",
        key=key,
    )
    if raw.strip():
        try:
            return decimal_value(raw)
        except ValueError as exc:
            container.error(f"{label} · {exc}")
    return None


def npv_page(records, profiles, workspace, persist, repository):
    grids = {
        grid["id"]: (record, grid)
        for record in records
        for offer in [record["data"]]
        for grid in offer["grids"]
        if tariff_rows(grid)
    }
    if not grids:
        st.info("Ajoutez une grille tarifaire pour simuler sa NPV.")
        return
    a, b, c = st.columns(3)
    key = a.selectbox(
        "Grille",
        list(grids),
        format_func=lambda value: (
            f"{grids[value][0]['data']['name']} · {grids[value][1]['name']}"
        ),
    )
    record, grid = grids[key]
    offer = record["data"]
    fluid = family(offer["fluid"])
    rows = tariff_rows(grid)
    row = rows[
        b.selectbox(
            "Ligne tarifaire",
            range(len(rows)),
            format_func=lambda i: f"{rows[i]['option']} · {rows[i]['dimension']}",
            key=f"npv-line-{key}",
        )
    ]
    option, dimension = row["option"], row["dimension"]
    day = c.date_input("Date des composantes", paris_today(), format="DD/MM/YYYY")
    kind = "PRVG" if fluid == "Gaz" else "TRVe"
    matches = [
        entry["data"]
        for entry in profiles
        if entry["data"]["fluid"] == offer["fluid"]
        and entry["data"]["option"] == option
        and entry["data"]["dimension"] == ("Z2" if fluid == "Gaz" else dimension)
    ]
    benchmark = next(
        (
            line
            for ref in reference_records(workspace, day)
            if ref["kind"] == kind
            for line in rate_rows(ref)
            if line["option"] == option
            and (fluid == "Gaz" or line.get("dimension") == dimension)
            and line.get("abo_ht" if fluid == "Gaz" else "abo_htt") not in ("", None)
            and line.get("avg_ht" if fluid == "Gaz" else "energy_htt") not in ("", None)
        ),
        {},
    )
    a, b, c = st.columns(3)
    volume = a.text_input(
        f"Conso (MWh/an){' · profil Z2' if fluid == 'Gaz' else ''}",
        matches[0]["volume"] if matches else "",
        key=f"npv-volume-{key}-{option}-{dimension}",
    )
    reference_fixed = b.text_input(
        f"{kind} fixe HT (€/an)",
        str(benchmark.get("abo_ht" if fluid == "Gaz" else "abo_htt", "")),
        key=f"npv-ref-abo-{key}-{option}-{dimension}-{day}",
    )
    ref_value = benchmark.get("avg_ht" if fluid == "Gaz" else "energy_htt")
    reference_variable = c.text_input(
        f"{kind} variable HT (€/MWh)",
        format((decimal_value(ref_value) * 1000).normalize(), "f")
        if ref_value is not None
        else "",
        key=f"npv-ref-energy-{key}-{option}-{dimension}-{day}",
    )

    schedules = shared_snapshot(
        workspace.list("shared_cost"), fluid, day.isoformat(), {}
    )
    network = shared_prices(schedules, "Z3" if fluid == "Gaz" else dimension, option)
    variables = market_defaults(workspace.list("market_costs"), fluid, day.isoformat())
    if "capacity" in network:
        variables["capacity"] = network["capacity"]
    variable_keys = (
        ("sourcing", "cee", "ce", "cpb", "origin")
        if fluid == "Gaz"
        else ("sourcing", "cee", "re", "capacity", "origin")
    )
    fixed_values = fixed_for_option(fixed_defaults(workspace, fluid), option)
    fixed_keys = ("management", "supplier", "bad_debt", "investment")
    stored = workspace.get("gas_ttc" if fluid == "Gaz" else "electric_ttc", "main")
    fta = (
        st.selectbox(
            "FTA",
            ("CU0", "CU4", "MU2", "MU4"),
            index=("CU0", "CU4", "MU2", "MU4").index(
                line_fta(grid.get("ttc_policy") or {}, dimension)
            ),
            key=f"npv-fta-{key}-{dimension}",
        )
        if fluid == "Électricité"
        else None
    )
    ttc_policy = standard_policy(fluid, stored["data"] if stored else None, fta)
    with st.expander("Coûts et composantes de la simulation"):
        st.caption(
            "Valeurs initialisées depuis les paramètres et le marché. Les ajustements sont propres à cette simulation."
        )
        scope = f"{key}-{option}-{dimension}-{day}-{fta}"
        fixed, variable = {}, {}
        for title, target, amounts, names, labels, unit in (
            (
                "Coûts fixes hors réseau",
                fixed,
                fixed_values,
                fixed_keys,
                FIXED,
                "€/an",
            ),
            (
                "Fourniture variable",
                variable,
                variables,
                variable_keys,
                VARIABLE[fluid],
                "€/MWh",
            ),
        ):
            st.markdown(f"**{title}**")
            for index, name in enumerate(names):
                if index % 3 == 0:
                    cols = st.columns(3)
                value = simulation_amount(
                    cols[index % 3],
                    f"{labels.get(name, name)} ({unit})",
                    amounts.get(name),
                    f"npv-{scope}-{name}",
                )
                if value is not None:
                    target[name] = value
        st.markdown("**Acheminement**")
        a, b, c = st.columns(3)
        network_fixed = simulation_amount(
            a,
            "Réseau fixe (€/an)",
            network.get("network_fixed"),
            f"npv-network-fixed-{scope}",
        )
        default_variable = network.get("network_base", network.get("network_hp"))
        if option == "HP/HC" and "network_hc" in network and "network_hp" in network:
            share = c.number_input(
                "Part HC (%)",
                0.0,
                100.0,
                float(matches[0]["hc_share"]) if matches else 40.0,
                key=f"npv-network-share-{scope}",
            )
            fraction = decimal_value(share) / 100
            default_variable = (
                decimal_value(network["network_hp"]) * (1 - fraction)
                + decimal_value(network["network_hc"]) * fraction
            )
        network_variable = simulation_amount(
            b,
            "Réseau variable (€/MWh)",
            default_variable,
            f"npv-network-variable-{scope}-{default_variable}",
        )
        st.markdown("**Taxes utilisées pour le TTC**")
        a, b, c, d = st.columns(4)
        category = option if fluid == "Gaz" else f"{fta}:{dimension}"
        try:
            cta_default = calculated_cta(schedules, option, dimension, fta)
        except ValueError as exc:
            st.caption(str(exc))
            cta_default = None
        if cta_default is None:
            cta_default = ttc_policy["cta_schedule"].get(category)
        if cta_default in (None, "") and fta == "CU0":
            cta_default = network.get("cta")
        cta = simulation_amount(a, "CTA (€/an)", cta_default, f"npv-cta-{scope}")
        excise = simulation_amount(
            b, "Accise (€/MWh)", network.get("excise"), f"npv-excise-{scope}"
        )
        ttc_policy["vat_override"] = {}
        for column, field, label in (
            (c, "vat_fixed", "TVA fixe (%)"),
            (d, "vat_energy", "TVA variable (%)"),
        ):
            rate = simulation_amount(
                column,
                label,
                network.get(field, ttc_policy["values"][field]),
                f"npv-{field}-{scope}",
            )
            if rate is not None:
                ttc_policy["vat_override"][field] = str(rate)
        if cta is not None:
            ttc_policy["cta_override"] = {
                category: str(cta),
            }
        if excise is not None:
            kind = "Accise gaz" if fluid == "Gaz" else "Accise électricité"
            schedules = {
                **schedules,
                kind: {
                    **schedules.get(kind, {}),
                    "date": day.isoformat(),
                    "values": {"excise": str(excise)},
                },
            }
    ttc_policy["shared"] = schedules
    old = workspace.get("npv_channels", key)
    source = (
        old["data"]["channels"]
        if old
        else [
            {
                "name": name,
                "cac": cost,
                "weight": weight,
                "target": "0",
                "r1": "",
                "r2": "",
                "r3": "",
                "churn": "",
                "lever": "0",
            }
            for name, cost, weight in CHANNELS
        ]
    )
    labels = {
        "name": "Canal",
        "cac": "CAC €/PDL",
        "weight": "Poids",
        "target": "Cible vs réf. %",
        "r1": "Rét. A1 %",
        "r2": "Rét. A2 %",
        "r3": "Rét. A3 %",
        "churn": "Churn LT %",
        "lever": "Levier marge %",
    }
    editor = st.data_editor(
        pd.DataFrame(source, columns=list(labels)),
        column_config={
            field: st.column_config.TextColumn(label, help=CHANNEL_HELP[field])
            for field, label in labels.items()
        },
        hide_index=True,
        num_rows="dynamic",
        key=f"npv-channels-{key}",
    )
    channels = [
        {
            field: str(record[field]) if pd.notna(record[field]) else ""
            for field in labels
        }
        for record in editor.to_dict("records")
        if pd.notna(record["name"]) and str(record["name"]).strip()
    ]
    if st.button("Enregistrer les canaux", icon=":material/save:"):
        persist(
            lambda: workspace.put(
                "npv_channels",
                key,
                {"channels": channels},
                old["revision"] if old else None,
            )
        )
    missing = [
        *(name for name in fixed_keys if name not in fixed),
        *(name for name in variable_keys if name not in variable),
    ]
    if missing:
        labels_by_cost = {**FIXED, **VARIABLE[fluid]}
        st.info(
            "Composantes manquantes dans Marché et composantes ou Coûts fixes · "
            + ", ".join(labels_by_cost.get(key, key) for key in missing)
        )
        return
    required = {
        "Consommation annuelle (MWh)": volume,
        f"{kind} fixe HT (€/an)": reference_fixed,
        f"{kind} variable HT (€/MWh)": reference_variable,
        "Réseau fixe (€/an)": network_fixed,
        "Réseau variable (€/MWh)": network_variable,
    }
    errors = []
    for label, value in required.items():
        try:
            if value is None or not str(value).strip():
                raise ValueError("Valeur manquante ou invalide.")
            decimal_value(value)
        except ValueError as exc:
            errors.append(f"{label} · {exc}")
    if errors:
        st.warning("\n\n".join(errors))
        return
    try:
        uplift = (
            "1.50"
            if option == "T1" or (fluid == "Électricité" and int(dimension) <= 6)
            else "2"
        )
        costs = offer_costs(
            volume,
            reference_fixed,
            reference_variable,
            network_fixed,
            network_variable,
            fixed,
            variable,
            uplift,
        )
        results = []
        for channel in channels:
            if any(not channel[field].strip() for field in labels):
                continue
            try:
                for field in labels:
                    if field != "name":
                        try:
                            decimal_value(channel[field])
                        except ValueError as exc:
                            raise ValueError(f"{labels[field]} · {exc}") from exc
                results.append(channel_result(costs, channel))
            except ValueError as exc:
                st.warning(f"{channel['name']} · {exc}")
        total_weight = sum(result["Poids"] for result in results)
        for result in results:
            result["Répartition (%)"] = (
                result["Poids"] / total_weight * 100 if total_weight else Decimal(0)
            )
    except ValueError as exc:
        st.warning(str(exc))
        return
    transferable = {}
    for result in results:
        try:
            tariff = calculated_row(
                {
                    "option": option if fluid == "Gaz" else "Base",
                    "dimension": dimension,
                    "abo_htt": str(costs["Abonnement vendu HTT (€/an)"]),
                    "energy_htt": str(result["Prix vendu HTT (€/MWh)"] / 1000),
                },
                ttc_policy,
            )
            transferable[result["Canal"]] = tariff
            result["Abonnement TTC (€/an)"] = float(tariff["abo_ttc"])
            result["Prix TTC (€/MWh)"] = float(tariff["energy_ttc"]) * 1000
            result["Facture TTC (€/an)"] = float(
                decimal_value(tariff["abo_ttc"])
                + decimal_value(tariff["energy_ttc"])
                * 1000
                * costs["Consommation annuelle (MWh)"]
            )
        except ValueError as exc:
            st.caption(
                f"TTC indisponible · {exc} Renseignez le barème ou la CTA dans Marché et composantes."
            )
            break
    metrics = st.columns((1.5, 1.5, 1.5, 1))
    metrics[0].metric("Coût annuel HTT", f"{costs['Coût total HTT (€/an)']:.2f} €")
    metrics[1].metric(
        "Abonnement vendu HTT", f"{costs['Abonnement vendu HTT (€/an)']:.0f} €"
    )
    metrics[2].metric(
        "NPV pondérée",
        f"{sum(r['NPV (€/PDL)'] * r['Poids'] for r in results) / total_weight:.2f} €"
        if total_weight
        else "—",
    )
    if metrics[3].button("Détail", icon=":material/functions:"):
        details(costs, fixed, variable, results)
    if results:
        st.dataframe(
            table_results(results),
            hide_index=True,
            column_config=tariff_column_config(
                {label for row in results for label in row}
            ),
        )
    if transferable and option in ("Base", "T1", "T2"):
        with st.popover("Reporter dans la grille"):
            channel = st.selectbox(
                "Canal à retenir", list(transferable), key=f"npv-apply-{key}"
            )
            st.caption(
                "Le calcul met à jour la ligne tarifaire. Les autres lignes conservent leurs prix enregistrés."
            )
            if st.button("Appliquer à la grille", type="primary"):

                def apply():
                    updated = deepcopy(offer)
                    target = next(
                        item for item in updated["grids"] if item["id"] == key
                    )
                    target["rows"] = [
                        transferable[channel]
                        if (entry["option"], entry["dimension"]) == (option, dimension)
                        else entry
                        for entry in tariff_rows(target)
                    ]
                    # A grid may contain prices from other contexts; record this calculation on its exact line.
                    target.pop("option", None)
                    target.setdefault("npv_calculations", {})[
                        f"{option} · {dimension}"
                    ] = {
                        "policy": ttc_policy,
                        "channel": channel,
                        "date": day.isoformat(),
                    }
                    repository.save(
                        Change(
                            str(record["id"]),
                            record["revision"],
                            updated,
                            "Application du tarif NPV",
                        )
                    )

                persist(apply)
    if len(results) != len(channels):
        st.caption(
            "Complétez les rétentions et le churn de chaque canal pour afficher tous les résultats."
        )
