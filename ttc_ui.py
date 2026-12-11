"""Données utilisées pour le passage du prix vendu HTT au TTC."""

import streamlit as st


def settings_ttc(workspace, persist):
    for tab, fluid in zip(st.tabs(("Électricité", "Gaz")), ("Électricité", "Gaz")):
        with tab:
            fluid_settings(workspace, persist, fluid)


def fluid_settings(workspace, persist, fluid):
    gas = fluid == "Gaz"
    network = "ATRT + ATRD" if gas else "TURPE"
    variable = (
        "Sourcing + CEE + CE + CPB + GO"
        if gas
        else "Sourcing + CEE + RE + capacité + GO"
    )
    st.table(
        [
            {"Étape": "Fourniture brute (€/MWh)", "Formule": variable},
            {
                "Étape": "Part variable du coût (€/an)",
                "Formule": f"(Fourniture brute + {network} variable en €/MWh) × consommation annuelle en MWh",
            },
            {
                "Étape": "Part fixe du coût (€/an)",
                "Formule": f"Gestion + rémunération fournisseur + bad debt {'T1/T2 ' if gas else ''}+ investissement bad debt + {network} fixe",
            },
            {
                "Étape": "Coût total HTT (€/an)",
                "Formule": "Part fixe du coût + part variable du coût",
            },
            {
                "Étape": "Abonnement HTVA (€/an)",
                "Formule": "Abonnement vendu HTT + CTA",
            },
            {
                "Étape": "Prix variable HTVA (€/MWh)",
                "Formule": "Prix variable vendu HTT + accise",
            },
            {
                "Étape": "Abonnement TTC (€/an)",
                "Formule": f"(Abonnement vendu HTT + {'CTA transport et distribution' if gas else 'CTA selon FTA et puissance'}) × (1 + TVA fixe)",
            },
            {
                "Étape": "Prix variable TTC (€/MWh)",
                "Formule": f"(Prix variable vendu HTT + accise {'gaz' if gas else 'électricité'}) × (1 + TVA variable)",
            },
            {
                "Étape": "CTA (€/an)",
                "Formule": "Abonnement annuel avec RF × (taux de distribution + taux de transport × coefficient de proportionnalité)"
                if gas
                else "Taux CTA × (gestion TURPE + comptage TURPE + coefficient de soutirage FTA × puissance en kVA)",
            },
            {
                "Étape": "Marge brute annuelle par PDL",
                "Formule": "CA annuel HTT − fourniture brute × consommation − réseau fixe − réseau variable × consommation",
            },
            {
                "Étape": "Taux de marge brute (%)",
                "Formule": "Marge brute annuelle ÷ CA annuel HTT × 100",
            },
            {
                "Étape": "Facture annuelle TTC (€/an)",
                "Formule": "Abonnement TTC + prix variable TTC × consommation annuelle",
            },
        ]
    )
    st.caption(
        "Sources et taux datés dans Marché et composantes · CTA, TVA, Accise et barèmes réseau."
    )
