"""
John Papa's Pizzeria DSL - local IDE

One shared screen for the receptionist and kitchen staff (orders), and a
separate screen for the Domain Expert (catalog CRUD), matching the roles
defined in the Rules and Grammar document:

  - Receptionist: create / edit / cancel orders (only while "pending").
  - Kitchen staff: advance an order's status forward, one step at a time.
  - Domain Expert: add/remove catalog items (crusts, sauces, cheeses,
    toppings, drinks) -- the only place CRUD on terminal symbols happens.
    The Domain Expert also has access to the Engine page, where the
    generated DSL models (catalog and orders) can be inspected.

Architecture, in DSL terms:
  - dsl_builder.py is the Engine: it parses and validates every model
    (catalog or order) against pizzeria.tx before anything is saved.
  - The Domain Expert IDE (/catalog, /engine) is a DESIGN-TIME / technical
    area: here the catalog *model* is authored and models can be inspected.
  - The Orders screens (/, /orders/...) are the RUNTIME system used by the
    receptionist and kitchen staff: they submit order *models* to the same
    Engine while the pizzeria operates, with no technical/model details
    exposed to them.
  All of this lives in one Flask app for simplicity, but these are
  different moments in the DSL's life, not the same thing.

Everything is persisted as JSON (data/orders.json, data/catalog.json).
Nothing leaves this machine.
"""

from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for, flash, session,
    Response,
)

import storage
from dsl_builder import (
    validate_order_data,
    validate_catalog_data,
    export_catalog_model,
    export_order_model,
)

app = Flask(__name__)
app.secret_key = "pizzeria-dsl-dev"  # local-only app, fine to hardcode

DOMAIN_EXPERTS = {
    "luis": {"name": "Luis", "password": "pizz@321!"},
    "manu": {"name": "Manu", "password": "pizz@321!"},
    "thelma": {"name": "Thelma", "password": "pizz@321!"},
}


def domain_expert_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("user") or session.get("role") != "domain_expert":
            flash("Please log in as a Domain Expert to access this page.", "error")
            next_url = request.url if request.method == "GET" else url_for("catalog_view")
            return redirect(url_for("login", next=next_url))
        return f(*args, **kwargs)
    return decorated_function

MAX_ITEM_ROWS = 8
MAX_TOPPINGS = 5


# ---------------------------------------------------------------- orders --

@app.route("/")
def index():
    orders = sorted(storage.load_orders(), key=lambda o: o["id"], reverse=True)
    return render_template(
        "index.html", orders=orders, status_flow=storage.STATUS_FLOW
    )


def _parse_items_from_form(form, catalog) -> list:
    items = []
    for i in range(1, MAX_ITEM_ROWS + 1):
        kind = form.get(f"item_type_{i}", "")
        if kind not in ("pizza", "drink"):
            continue

        quantity_raw = form.get(f"quantity_{i}", "").strip()
        try:
            quantity = int(quantity_raw)
        except ValueError:
            quantity = 0

        if kind == "pizza":
            toppings = form.getlist(f"toppings_{i}")[:MAX_TOPPINGS]
            items.append(
                {
                    "type": "pizza",
                    "quantity": quantity,
                    "crust": form.get(f"crust_{i}", ""),
                    "sauce": form.get(f"sauce_{i}", ""),
                    "cheese": form.get(f"cheese_{i}", ""),
                    "toppings": toppings,
                }
            )
        else:
            items.append(
                {
                    "type": "drink",
                    "quantity": quantity,
                    "drink": form.get(f"drink_{i}", ""),
                }
            )
    return items


@app.route("/orders/new", methods=["GET", "POST"])
def new_order():
    catalog = storage.load_catalog()

    if request.method == "POST":
        order = {
            "customer": request.form.get("customer", "").strip(),
            "contact": request.form.get("contact", "").strip(),
            "status": "pending",
            "items": _parse_items_from_form(request.form, catalog),
        }

        if not order["items"]:
            errors = ["An order needs at least one item."]
        else:
            ok, errors = validate_order_data(order, catalog)

        if not errors:
            storage.create_order(order)
            flash("Order created.", "success")
            return redirect(url_for("index"))

        return render_template(
            "order_form.html",
            catalog=catalog,
            order=order,
            errors=errors,
            max_rows=MAX_ITEM_ROWS,
            form_title="New order",
        )

    return render_template(
        "order_form.html",
        catalog=catalog,
        order=None,
        errors=[],
        max_rows=MAX_ITEM_ROWS,
        form_title="New order",
    )


@app.route("/orders/<int:order_id>/edit", methods=["GET", "POST"])
def edit_order(order_id):
    catalog = storage.load_catalog()
    existing = storage.get_order(order_id)

    if existing is None:
        flash("Order not found.", "error")
        return redirect(url_for("index"))

    if existing["status"] != "pending":
        flash("Only pending orders can be edited.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        order = {
            "id": order_id,
            "customer": request.form.get("customer", "").strip(),
            "contact": request.form.get("contact", "").strip(),
            "status": "pending",
            "items": _parse_items_from_form(request.form, catalog),
        }

        if not order["items"]:
            errors = ["An order needs at least one item."]
        else:
            ok, errors = validate_order_data(order, catalog)

        if not errors:
            storage.update_order(order)
            flash("Order updated.", "success")
            return redirect(url_for("index"))

        return render_template(
            "order_form.html",
            catalog=catalog,
            order=order,
            errors=errors,
            max_rows=MAX_ITEM_ROWS,
            form_title=f"Edit order #{order_id}",
        )

    return render_template(
        "order_form.html",
        catalog=catalog,
        order=existing,
        errors=[],
        max_rows=MAX_ITEM_ROWS,
        form_title=f"Edit order #{order_id}",
    )


@app.route("/orders/<int:order_id>/cancel", methods=["POST"])
def cancel_order(order_id):
    order = storage.get_order(order_id)
    if order is None:
        flash("Order not found.", "error")
    elif order["status"] != "pending":
        flash("Only pending orders can be cancelled.", "error")
    else:
        storage.set_status(order_id, "cancelled")
        flash(f"Order #{order_id} cancelled.", "success")
    return redirect(url_for("index"))


@app.route("/orders/<int:order_id>/advance", methods=["POST"])
def advance_order(order_id):
    order = storage.get_order(order_id)
    if order is None:
        flash("Order not found.", "error")
        return redirect(url_for("index"))

    flow = storage.STATUS_FLOW
    if order["status"] not in flow:
        flash("This order can no longer move forward.", "error")
        return redirect(url_for("index"))

    idx = flow.index(order["status"])
    if idx == len(flow) - 1:
        flash("Order is already completed.", "error")
        return redirect(url_for("index"))

    storage.set_status(order_id, flow[idx + 1])
    flash(f"Order #{order_id} moved to '{flow[idx + 1]}'.", "success")
    return redirect(url_for("index"))


# ----------------------------------------------------------------- auth --

@app.route("/login", methods=["GET", "POST"])
def login():
    next_url = request.args.get("next") or request.form.get("next") or url_for("catalog_view")

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        expert = DOMAIN_EXPERTS.get(username.lower())
        if expert and expert["password"] == password:
            session["user"] = expert["name"]
            session["role"] = "domain_expert"
            flash(f"Welcome, {expert['name']}! Logged in as Domain Expert.", "success")
            return redirect(next_url)

        flash("Invalid username or password.", "error")
        return render_template("login.html", username=username, next=next_url)

    return render_template("login.html", next=next_url)


@app.route("/logout")
def logout():
    session.pop("user", None)
    session.pop("role", None)
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# --------------------------------------------------------------- catalog --

@app.route("/catalog", methods=["GET", "POST"])
@domain_expert_required
def catalog_view():
    catalog = storage.load_catalog()
    errors = []

    if request.method == "POST":
        action = request.form.get("action")
        category = request.form.get("category")
        value = (request.form.get("value") or "").strip().lower()

        if category not in catalog:
            errors = [f"Unknown category: {category}"]
        elif action == "add":
            if not value:
                errors = ["Enter a name before adding."]
            elif value in catalog[category]:
                errors = [f"'{value}' already exists in {category}."]
            else:
                new_catalog = {**catalog, category: catalog[category] + [value]}
                ok, errors = validate_catalog_data(new_catalog)
                if ok:
                    storage.save_catalog(new_catalog)
                    flash(f"Added '{value}' to {category}.", "success")
                    return redirect(url_for("catalog_view"))
        elif action == "remove":
            if value not in catalog[category]:
                errors = [f"'{value}' is not in {category}."]
            else:
                new_catalog = {
                    **catalog,
                    category: [v for v in catalog[category] if v != value],
                }
                ok, errors = validate_catalog_data(new_catalog)
                if ok:
                    storage.save_catalog(new_catalog)
                    flash(f"Removed '{value}' from {category}.", "success")
                    return redirect(url_for("catalog_view"))
        elif action == "update":
            old_value = (request.form.get("old_value") or "").strip().lower()
            if old_value not in catalog[category]:
                errors = [f"'{old_value}' is not in {category}."]
            elif not value:
                errors = ["Enter a new name before saving."]
            elif value == old_value:
                flash("No changes to save.", "success")
                return redirect(url_for("catalog_view"))
            elif value in catalog[category]:
                errors = [f"'{value}' already exists in {category}."]
            else:
                new_catalog = {
                    **catalog,
                    category: [
                        value if v == old_value else v for v in catalog[category]
                    ],
                }
                ok, errors = validate_catalog_data(new_catalog)
                if ok:
                    storage.save_catalog(new_catalog)
                    flash(f"Renamed '{old_value}' to '{value}' in {category}.", "success")
                    return redirect(url_for("catalog_view"))

    return render_template("catalog.html", catalog=catalog, errors=errors)


# ---------------------------------------------------------------- engine --
# Domain Expert-only, technical area: where generated DSL models can be
# inspected. Deliberately separate from the Orders screens above, which
# are the plain end-user (receptionist / kitchen) runtime UI.

@app.route("/engine")
@domain_expert_required
def engine_view():
    orders = sorted(storage.load_orders(), key=lambda o: o["id"], reverse=True)
    return render_template("engine.html", orders=orders)


@app.route("/catalog/model")
@domain_expert_required
def catalog_model():
    """Show the generated DSL model (plain text) for the current catalog."""
    catalog = storage.load_catalog()
    model_text = export_catalog_model(catalog)
    return render_template(
        "model_view.html",
        title="Catalog - Generated Model",
        back_url=url_for("engine_view"),
        back_label="Back to Engine",
        download_name="catalog.pizza",
        model_text=model_text,
    )


@app.route("/catalog/model/download")
@domain_expert_required
def catalog_model_download():
    catalog = storage.load_catalog()
    model_text = export_catalog_model(catalog)
    return Response(
        model_text,
        mimetype="text/plain",
        headers={"Content-Disposition": "attachment; filename=catalog.pizza"},
    )


@app.route("/orders/<int:order_id>/model")
@domain_expert_required
def order_model(order_id):
    """Show the generated DSL model (plain text) for a single order."""
    order = storage.get_order(order_id)
    if order is None:
        flash("Order not found.", "error")
        return redirect(url_for("engine_view"))

    catalog = storage.load_catalog()
    model_text = export_order_model(order, catalog)
    return render_template(
        "model_view.html",
        title=f"Order #{order_id} - Generated Model",
        back_url=url_for("engine_view"),
        back_label="Back to Engine",
        download_name=f"order-{order_id}.pizza",
        model_text=model_text,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)