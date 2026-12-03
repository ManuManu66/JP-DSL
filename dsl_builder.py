"""
This module IS the Pizzeria DSL Engine: the component that takes a model
(catalog or order, as real Pizzeria DSL text) and interprets it — parsing
it with textX against our pizzeria.tx grammar, then running it through the
validators (validator.py, validate_catalog.py) that enforce every business
rule the grammar itself cannot.

The IDE (app.py) never writes to storage directly. Every create/update/
delete first comes through here: we render the JSON the IDE works with
back into a real DSL *model* (plain text that conforms to pizzeria.tx),
hand that model to the Engine to be parsed and validated, and only save it
if the Engine accepts it. If the grammar or the validators reject it,
nothing is saved.

Design-time vs. runtime:
  - The Domain Expert IDE (/catalog) is a DESIGN-TIME tool: it is where the
    catalog *model* is authored and changed.
  - The Orders screens (/, /orders/...) are the RUNTIME system: they use
    this same Engine to parse and validate each order *model* against the
    current catalog model while the pizzeria is actually operating.
"""

import os
from textx import metamodel_from_file

GRAMMAR_PATH = os.path.join(os.path.dirname(__file__), "pizzeria.tx")
_mm = metamodel_from_file(GRAMMAR_PATH)


def _escape(value: str) -> str:
    # The grammar's STRING token doesn't define escape sequences, so we
    # just strip quotes the user might have typed instead of rejecting them.
    return (value or "").replace('"', "'")


def render_catalog_block(catalog: dict) -> str:
    return (
        "catalog {\n"
        f"    crusts: {', '.join(catalog['crusts'])}\n"
        f"    sauces: {', '.join(catalog['sauces'])}\n"
        f"    cheeses: {', '.join(catalog['cheeses'])}\n"
        f"    toppings: {', '.join(catalog['toppings'])}\n"
        f"    drinks: {', '.join(catalog['drinks'])}\n"
        "}\n"
    )


def _render_item(item: dict) -> str:
    if item["type"] == "pizza":
        toppings = item.get("toppings") or []
        lines = [
            f"        {item['quantity']} pizza {{",
            f"            crust: {item['crust']},",
            f"            sauce: {item['sauce']},",
            f"            cheese: {item['cheese']}" + ("," if toppings else ""),
        ]
        if toppings:
            lines.append(f"            toppings: {', '.join(toppings)}")
        lines.append("        }")
        return "\n".join(lines) + "\n"
    else:  # drink
        return f"        {item['quantity']} drink {item['drink']}\n"


def render_order_block(order: dict) -> str:
    items_text = "\n".join(_render_item(i) for i in order["items"])
    return (
        "order {\n"
        f'    customer: "{_escape(order["customer"])}"\n'
        f'    contact: "{_escape(order["contact"])}"\n'
        f"    status: {order['status']}\n"
        "    items {\n"
        f"{items_text}"
        "    }\n"
        "}\n"
    )


def validate_catalog_data(catalog: dict):
    """Parse + validate a standalone catalog block. Returns (ok, errors)."""
    from validate_catalog import validate_catalog

    text = render_catalog_block(catalog)
    try:
        model = _mm.model_from_str(text)
    except Exception as exc:
        return False, [f"Grammar error: {exc}"]

    catalog_model = model.declarations[0]
    errors = validate_catalog(catalog_model)
    return (len(errors) == 0), errors


def validate_order_data(order: dict, catalog: dict):
    """Parse + validate a single order against the given catalog.

    Returns (ok, errors).
    """
    from validator import validate_order

    text = render_catalog_block(catalog) + "\n" + render_order_block(order)
    try:
        model = _mm.model_from_str(text)
    except Exception as exc:
        return False, [f"Grammar error: {exc}"]

    catalog_model = next(
        d for d in model.declarations if d.__class__.__name__ == "CatalogDecl"
    )
    order_model = next(
        d for d in model.declarations if d.__class__.__name__ == "OrderDecl"
    )
    errors = validate_order(order_model, catalog_model)
    return (len(errors) == 0), errors


# --------------------------------------------------------------- models --
# These two functions are what make the generated models *visible*: they
# don't validate anything new, they just return the same DSL text the
# Engine already builds internally, so it can be shown or downloaded.

def export_catalog_model(catalog: dict) -> str:
    """Return the current catalog as a real Pizzeria DSL model (text)."""
    return render_catalog_block(catalog)


def export_order_model(order: dict, catalog: dict) -> str:
    """Return a single order (plus the catalog it depends on) as a real
    Pizzeria DSL model (text)."""
    return render_catalog_block(catalog) + "\n" + render_order_block(order)
