"""Styles du registre Streamlit."""

import streamlit as st

STYLES = """
<style>
[data-testid="stMainBlockContainer"] {max-width: 86rem; padding-top: 2.65rem;}
[data-testid="stSidebarContent"] {padding-top: .9rem;}
[data-testid="stMetric"] {background: #111E31; min-height: 7rem;}
[class*="st-key-b2c-summary-"] {
  min-height: 11.5rem; box-sizing: border-box; padding: 1.15rem 1.25rem;
  border-radius: .85rem; background: #172941;
}
.st-key-b2c-summary-grids {background: #183240;}
.st-key-b2c-summary-due {background: #262b43;}
[class*="st-key-b2c-summary-"] [data-testid="stMetric"] {
  background: transparent; min-height: auto; padding: 0;
}
[data-testid="stMetricValue"] {color: #83F0D4;}
[data-testid="stHeading"] h1, [data-testid="stHeading"] h2 {letter-spacing: -.035em;}
[data-testid="stSidebar"] {border-right: 1px solid #263954;}
[data-testid="stSidebarNav"] {padding-top: 1rem;}
[data-testid="stSidebarNav"]::before {
    content: "Énergie Pricing"; display: block; margin: .35rem 1.4rem 1.15rem;
    border-bottom: 1px solid #344763; padding-bottom: 1rem; color: #edf4ff;
    font-size: 1.32rem; font-weight: 760; letter-spacing: -.04em;
}
[data-testid="stSidebarNavLink"] {
    margin: .19rem 0; min-height: 2.7rem; border: 1px solid transparent;
    border-radius: .65rem; font-weight: 550;
}
[data-testid="stSidebarNavLink"]:hover {background: #1C2A41;}
[data-testid="stSidebarNavLink"][aria-current="page"], [data-testid="stSidebarNavLink"][aria-selected="true"] {
    background: #193842; border-color: #387c79; color: #a3f4df;
}
[class*="st-key-offer-card-"] [data-testid="stExpander"] summary strong {font-size: 1.15rem; color: #f5f8ff;}
[class*="st-key-offer-card-"] [data-testid="stExpander"] summary {line-height: 1.5;}
[class*="st-key-grid-row-"], [class*="st-key-offer-card-"] {position:relative; isolation:isolate; overflow:clip;}
[class*="st-key-grid-row-selected-"], [class*="st-key-offer-card-selected-"] {
  background:#182e49; box-shadow:inset 3px 0 #83F0D4; border-radius:.6rem;
}
:is([class*="st-key-grid-row-"],[class*="st-key-offer-card-"]) :is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) {
  position:absolute; inset:0; z-index:1; width:100% !important; height:100% !important;
}
:is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) [data-testid="stButton"],
:is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) button {
  width:100% !important; height:100% !important;
}
:is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) button {opacity:0;cursor:pointer;}
:is([class*="st-key-grid-row-"],[class*="st-key-offer-card-"]) [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
  z-index:2; pointer-events:none;
}
:is([class*="st-key-grid-row-"],[class*="st-key-offer-card-"]) [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child button {pointer-events:auto;}
:is([class*="st-key-grid-row-"],[class*="st-key-offer-card-"]):has(:is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) button:hover) {background:#162642;}
:is([class*="st-key-grid-row-"],[class*="st-key-offer-card-"]):has(:is([class*="st-key-select-grid-"],[class*="st-key-select-offer-"]) button:focus-visible) {outline:2px solid #83F0D4;}
[class*="st-key-library-active-filters"] {position:relative; z-index:2;}
@media (max-width: 700px) {
    [data-testid="stMainBlockContainer"] {padding-top: 1.65rem;}
}
</style>
"""


def apply_theme():
    st.html(STYLES)
