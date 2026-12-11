"""Expressions de pricing en arithmétique décimale, sans exécution Python."""

import ast
import operator
from decimal import Decimal, DecimalException
from functools import lru_cache

from domain import decimal_value

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
CONTEXT = {
    "htt": {"COUT", "RESEAU", "MARGE"},
    "htva": {"HTT", "CTA", "ACCISE", "RESEAU", "TAUX_TVA"},
    "ttc": {"HTVA", "HTT", "CTA", "ACCISE", "RESEAU", "TAUX_TVA"},
    "margin": {"REVENU", "COUT", "CONSO"},
}


def default_formulas(fluid):
    return {
        "fixed": {
            "htt": "COUT + RESEAU",
            "htva": "HTT + CTA" if fluid == "Électricité" else "HTT",
            "ttc": "HTVA * (1 + TAUX_TVA)",
            "margin": "REVENU - COUT",
        },
        "energy": {
            "htt": "COUT + RESEAU + MARGE",
            "htva": "HTT + ACCISE" if fluid == "Électricité" else "HTT",
            "ttc": "HTVA * (1 + TAUX_TVA)",
            "margin": "REVENU - COUT",
        },
    }


@lru_cache(maxsize=256)
def parse_formula(expression, stage):
    if (
        not isinstance(expression, str)
        or not expression.strip()
        or len(expression) > 400
    ):
        raise ValueError("Saisissez une formule de 1 à 400 caractères.")
    expression = expression.strip()
    try:
        tree = ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(
            "Expression invalide. Utilisez le point pour les décimales."
        ) from exc
    if sum(1 for _ in ast.walk(tree)) > 120:
        raise ValueError("La formule contient trop d’opérations.")
    names = set()

    def inspect(node):
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            inspect(node.left)
            inspect(node.right)
        elif isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.UAdd, ast.USub)
        ):
            inspect(node.operand)
        elif isinstance(node, ast.Name) and node.id in CONTEXT[stage]:
            names.add(node.id)
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float):
            decimal_value(ast.get_source_segment(expression, node))
        else:
            raise ValueError(
                "Utilisez les variables indiquées et les opérateurs +, −, *, / et les parenthèses."
            )

    inspect(tree)
    return tree, frozenset(names)


def evaluate(expression, stage, values):
    expression = expression.strip()
    tree, _ = parse_formula(expression, stage)

    def visit(node):
        if isinstance(node, ast.BinOp):
            return OPERATORS[type(node.op)](visit(node.left), visit(node.right))
        if isinstance(node, ast.UnaryOp):
            value = visit(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.Name):
            return decimal_value(values[node.id])
        return decimal_value(ast.get_source_segment(expression, node))

    try:
        result = visit(tree)
    except DecimalException as exc:
        raise ValueError(
            "La formule ne peut pas être calculée pour ces valeurs."
        ) from exc
    if not result.is_finite() or abs(result) > Decimal("1e15"):
        raise ValueError("Le résultat de la formule est hors limites.")
    return result


def normalized_formulas(formulas):
    output = {}
    example = {
        "COUT": 90,
        "MARGE": 5,
        "RESEAU": 20,
        "HTT": 120,
        "HTVA": 130,
        "CTA": 10,
        "ACCISE": 8,
        "TAUX_TVA": ".20",
        "REVENU": 150,
        "CONSO": 4,
    }
    for group in ("fixed", "energy"):
        output[group] = {}
        for stage in CONTEXT:
            expression = formulas[group][stage].strip().replace("−", "-")
            try:
                evaluate(expression, stage, example)
            except ValueError as exc:
                title = "Abonnement" if group == "fixed" else "Énergie"
                raise ValueError(f"{title} · {stage.upper()} · {exc}") from exc
            output[group][stage] = expression
    return output


def gross_margin(formulas, revenue_fixed, revenue_energy, fixed, variable, volume):
    fixed_margin = evaluate(
        formulas["fixed"]["margin"],
        "margin",
        {"REVENU": revenue_fixed, "COUT": fixed, "CONSO": volume},
    )
    energy_margin = evaluate(
        formulas["energy"]["margin"],
        "margin",
        {"REVENU": revenue_energy, "COUT": variable * volume, "CONSO": volume},
    )
    return fixed_margin, fixed_margin + energy_margin
