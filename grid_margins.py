"""Marge brute enregistrée par ligne, sous forme de coefficients par profil."""

from domain import decimal_value, tariff_rows
from management_costs import line_costs
from pricing import complete_prices, gross_pdl


def materialize_gross_margins(grid):
    margins = {}
    policy = grid.get("ttc_policy")
    for row in tariff_rows(grid):
        if not complete_prices(row, "htt"):
            continue
        try:
            costs = line_costs(grid, row, 0, {})
            if not costs:
                continue
            fixed = gross_pdl(row, 0, 0, costs, policy)
            peak = gross_pdl(row, 1, 0, costs, policy)
            off_peak = (
                gross_pdl(row, 1, 100, line_costs(grid, row, 100, {}), policy)
                if row["option"] == "HP/HC"
                else peak
            )
        except (ValueError, KeyError):
            continue
        margins[f"{row['option']} · {row['dimension']}"] = {
            field: [
                str(fixed[field]),
                str(peak[field] - fixed[field]),
                str(off_peak[field] - peak[field]),
            ]
            for field in ("revenue", "supply", "network", "margin")
        }
    grid["gross_margin_basis"] = margins


def stored_gross_margin(grid, row, volume, share):
    basis = grid.get("gross_margin_basis", {}).get(
        f"{row['option']} · {row['dimension']}"
    )
    if not basis:
        return None
    volume = decimal_value(volume)
    fraction = decimal_value(share) / 100
    amounts = {}
    for field, coefficients in basis.items():
        fixed, peak, spread = map(decimal_value, coefficients)
        amounts[field] = fixed + volume * (peak + fraction * spread)
    amounts["rate"] = (
        amounts["margin"] / amounts["revenue"] * 100 if amounts["revenue"] else None
    )
    return amounts
