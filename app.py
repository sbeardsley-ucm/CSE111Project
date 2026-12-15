"""
Comprehensive Dining Archiver: Streamlit interface.

Run with:  streamlit run app.py

The sidebar picks a role (Server, Chef, Manager, Browse data) and an action.
Each action collects its inputs with widgets and calls a function in db.py.
No SQL is written in this file.
"""

from datetime import date

import pandas as pd
import streamlit as st

import db

st.set_page_config(page_title="Dining Archiver", layout="wide")


# ============================================================================
# Helpers
# ============================================================================

def show_flash():
    """Show the success message saved by the previous action, once."""
    message = st.session_state.pop("flash", None)
    if message:
        st.success(message)


def run(action, *args, success):
    """Call a db function; on success save a message and refresh the page."""
    try:
        result = action(*args)
    except db.DBError as err:
        st.error(str(err))
        return
    st.session_state["flash"] = success(result) if callable(success) else success
    st.rerun()


def table(data, empty="Nothing to show."):
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    if df.empty:
        st.info(empty)
    else:
        st.dataframe(df, hide_index=True)


def choose(label, options, key, empty=None):
    """Selectbox over {id: label}. Returns the chosen id, or None if no options."""
    if not options:
        st.info(empty or f"No choices available for {label.lower()}.")
        return None
    return st.selectbox(label, list(options), format_func=options.get, key=key)


def order_options(statuses=db.ACTIVE_STATUSES):
    return {
        o["order_id"]: (f"#{o['order_id']} · table {o['table_number']} · {o['server']} · "
                        f"{o['status']} · ${o['total']:.2f}")
        for o in db.list_orders(statuses)
    }


def server_options(exclude=None):
    return {e["employee_id"]: e["name"]
            for e in db.list_employees(role="server")
            if e["employee_id"] != exclude}


def menu_options(available_only=False):
    return {
        m["item_id"]: (f"{m['name']} · {m['category']} · ${m['price']:.2f}"
                       + ("" if m["is_available"] else " · unavailable"))
        for m in db.list_menu_items(available_only)
    }


def ingredient_options():
    return {i["ingredient_id"]: f"{i['name']} ({i['stock_qty']:g} {i['unit']} in stock)"
            for i in db.list_ingredients()}


def supplier_options():
    return {s["supplier_id"]: s["name"] for s in db.list_suppliers()}


def date_range(key):
    """Date range picker defaulting to the span of the data."""
    lo, hi = db.activity_date_range()
    picked = st.date_input("Date range", (lo, hi), key=key)
    if isinstance(picked, (tuple, list)) and len(picked) == 2:
        return picked[0].isoformat(), picked[1].isoformat()
    st.info("Pick an end date to finish the range.")
    return None


def show_bill(order_id):
    bal = db.order_balance(order_id)
    c1, c2, c3 = st.columns(3)
    c1.metric("Bill total", f"${bal['total']:.2f}")
    c2.metric("Paid", f"${bal['paid']:.2f}")
    c3.metric("Remaining", f"${bal['remaining']:.2f}")
    table(db.order_bill(order_id), "No items on this order yet.")


# ============================================================================
# Server pages
# ============================================================================

def server_active_orders():
    st.subheader("Active orders")
    orders = db.list_orders()
    table(orders, "There are no open or served orders right now.")
    if orders:
        order_id = choose("Show the bill for", order_options(), "active_bill")
        show_bill(order_id)


def server_open_order():
    st.subheader("Open a new order")
    with st.form("open_order"):
        employee_id = choose("Server", server_options(), "open_server")
        table_number = st.number_input("Table number", min_value=1, max_value=50, step=1)
        if st.form_submit_button("Open order") and employee_id:
            run(db.open_order, employee_id, int(table_number),
                success=lambda oid: f"Opened order #{oid} at table {int(table_number)}.")


def server_add_item():
    st.subheader("Add an item to an order")
    order_id = choose("Order", order_options(), "add_order",
                      empty="Open an order first.")
    if not order_id:
        return
    with st.form("add_item"):
        item_id = choose("Menu item", menu_options(available_only=True), "add_item_id")
        quantity = st.number_input("Quantity", min_value=1, max_value=20, step=1)
        notes = st.text_input("Notes (optional)", placeholder="e.g. no onions")
        if st.form_submit_button("Add to order") and item_id:
            run(db.add_order_item, order_id, item_id, int(quantity), notes,
                success=lambda name: f"Added {int(quantity)} x {name} to order #{order_id}. "
                                     "Ingredient stock was updated.")
    st.markdown("**Current bill**")
    show_bill(order_id)


def server_change_item():
    st.subheader("Change or remove an item")
    order_id = choose("Order", order_options(), "change_order",
                      empty="There are no active orders.")
    if not order_id:
        return
    items = db.order_items(order_id)
    opts = {i["item_id"]: f"{i['name']} · qty {i['quantity']} · ${i['unit_price']:.2f}"
            for i in items}
    item_id = choose("Item", opts, "change_item", empty="This order has no items.")
    if not item_id:
        return
    current = next(i["quantity"] for i in items if i["item_id"] == item_id)
    with st.form("change_item_form"):
        quantity = st.number_input("New quantity", min_value=1, max_value=20,
                                   value=int(current), step=1)
        c1, c2 = st.columns(2)
        update = c1.form_submit_button("Update quantity")
        remove = c2.form_submit_button("Remove item")
    if update:
        run(db.update_item_quantity, order_id, item_id, int(quantity),
            success=f"Quantity changed to {int(quantity)}.")
    if remove:
        run(db.remove_order_item, order_id, item_id, success="Item removed from the order.")
    st.markdown("**Current bill**")
    show_bill(order_id)


def server_mark_served():
    st.subheader("Mark an order served")
    order_id = choose("Open order", order_options(("open",)), "served_order",
                      empty="There are no open orders waiting to be served.")
    if order_id and st.button("Mark served"):
        run(db.mark_served, order_id, success=f"Order #{order_id} marked served.")


def server_payment():
    st.subheader("Record a payment")
    order_id = choose("Order", order_options(), "pay_order",
                      empty="There are no active orders to pay.")
    if not order_id:
        return
    show_bill(order_id)
    remaining = db.order_balance(order_id)["remaining"]
    if remaining <= 0:
        st.info("Add items to this order before taking payment.")
        return
    with st.form("payment"):
        amount = st.number_input("Amount ($)", min_value=0.01, max_value=float(remaining),
                                 value=float(remaining), step=1.0, format="%.2f",
                                 help="Enter less than the balance to split the check.")
        method = st.selectbox("Method", db.PAYMENT_METHODS,
                              format_func=lambda m: m.replace("_", " "))
        tip = st.number_input("Tip ($)", min_value=0.0, value=0.0, step=1.0, format="%.2f")
        if st.form_submit_button("Record payment"):
            run(db.record_payment, order_id, amount, method, tip,
                success=lambda r: (f"Payment recorded. Order #{order_id} is paid and closed."
                                   if r["closed"] else
                                   f"Payment recorded. ${r['remaining']:.2f} still owed "
                                   f"on order #{order_id}."))


def server_reassign():
    st.subheader("Reassign an order to another server")
    orders = {o["order_id"]: o for o in db.list_orders()}
    order_id = choose("Order", order_options(), "reassign_order",
                      empty="There are no active orders.")
    if not order_id:
        return
    new_server = choose("New server", server_options(exclude=orders[order_id]["employee_id"]),
                        "reassign_server")
    if new_server and st.button("Reassign"):
        run(db.reassign_order, order_id, new_server,
            success=f"Order #{order_id} reassigned.")


def server_void():
    st.subheader("Void an order")
    order_id = choose("Order", order_options(), "void_order",
                      empty="There are no active orders.")
    if not order_id:
        return
    show_bill(order_id)
    confirm = st.checkbox("I want to void this order")
    if st.button("Void order", disabled=not confirm):
        run(db.void_order, order_id, success=f"Order #{order_id} voided.")


# ============================================================================
# Chef pages
# ============================================================================

def chef_stock():
    st.subheader("Ingredient stock")
    problems = st.checkbox("Show only low and out-of-stock ingredients", value=True)
    table(db.stock_status(problems), "Every ingredient is above its reorder level.")


def chef_delivery():
    st.subheader("Log a delivery")
    with st.form("delivery"):
        supplier_id = choose("Supplier", supplier_options(), "del_supplier")
        ingredient_id = choose("Ingredient", ingredient_options(), "del_ingredient")
        quantity = st.number_input("Quantity received", min_value=0.1, value=10.0, step=1.0)
        unit_cost = st.number_input("Cost per unit ($)", min_value=0.0, value=1.0,
                                    step=0.25, format="%.2f")
        if st.form_submit_button("Log delivery") and supplier_id and ingredient_id:
            run(db.log_delivery, supplier_id, ingredient_id, quantity, unit_cost,
                success=lambda r: (f"Delivery logged. {r['ingredient']} stock is now "
                                   f"{r['stock']:g} {r['unit']}."
                                   + (f" Back on the menu: {', '.join(r['reenabled'])}."
                                      if r["reenabled"] else "")))


def chef_kitchen_status():
    st.subheader("Which dishes can be made")
    df = db.kitchen_status()
    statuses = ["All"] + sorted(df["kitchen_status"].unique())
    pick = st.selectbox("Filter", statuses)
    table(df if pick == "All" else df[df["kitchen_status"] == pick])


def chef_availability():
    st.subheader("Take a dish on or off the menu")
    item_id = choose("Dish", menu_options(), "avail_item")
    if not item_id:
        return
    with st.form("availability"):
        available = st.radio("Status", ["Available", "Unavailable"], horizontal=True)
        if st.form_submit_button("Save"):
            run(db.set_item_availability, item_id, available == "Available",
                success=f"Dish marked {available.lower()}.")


def chef_recipe():
    st.subheader("View a recipe")
    item_id = choose("Dish", menu_options(), "recipe_view")
    if item_id:
        df = db.recipe(item_id)
        table(df, "This dish has no recipe yet. A manager can add one.")
        if not df.empty:
            st.metric("Ingredient cost per serving", f"${df['cost_per_serving'].sum():.2f}")


# ============================================================================
# Manager reports
# ============================================================================

def report_sales():
    st.subheader("Sales summary")
    rng = date_range("sales_range")
    if not rng:
        return
    s = db.sales_summary(*rng)
    c = st.columns(5)
    c[0].metric("Revenue", f"${s['revenue']:,.2f}")
    c[1].metric("Tips", f"${s['tips']:,.2f}")
    c[2].metric("Orders paid", s["orders"])
    c[3].metric("Payments", s["payments"])
    c[4].metric("Average payment", f"${s['avg_payment']:.2f}")
    st.markdown("**By payment method**")
    table(db.sales_by_method(*rng), "No payments in this range.")


def report_ledger():
    st.subheader("Daily money in and out")
    rng = date_range("ledger_range")
    if not rng:
        return
    df = db.daily_ledger(*rng)
    if df.empty:
        st.info("No sales or deliveries in this range.")
        return
    pivot = (df.pivot_table(index="day", columns="entry_type", values="amount",
                            aggfunc="sum", fill_value=0)
               .reindex(columns=["sales", "supply cost"], fill_value=0))
    pivot["net"] = (pivot["sales"] - pivot["supply cost"]).round(2)
    st.bar_chart(pivot[["sales", "supply cost"]])
    table(pivot.reset_index())


def report_servers():
    st.subheader("Server performance")
    rng = date_range("server_range")
    min_orders = st.number_input("Only servers with at least this many orders",
                                 min_value=0, value=0, step=1)
    if rng:
        table(db.server_performance(*rng, int(min_orders)),
              "No servers meet that minimum.")


def report_top_sellers():
    st.subheader("Top sellers per category")
    top_n = st.slider("Show the top", min_value=1, max_value=5, value=2)
    table(db.top_sellers(top_n), "No sales yet.")


def report_margins():
    st.subheader("Dish cost and margin")
    category = st.selectbox("Category", ["All"] + db.CATEGORIES)
    df = db.dish_margins(None if category == "All" else category)
    table(df)
    if not df.empty:
        st.bar_chart(df.set_index("dish")["margin"])


def report_supplier_spending():
    st.subheader("Supplier spending")
    rng = date_range("supplier_range")
    min_spent = st.number_input("Only suppliers paid at least ($)", min_value=0.0,
                                value=0.0, step=50.0)
    if rng:
        table(db.supplier_spending(*rng, min_spent), "No suppliers meet that amount.")


def report_supplier_prices():
    st.subheader("Compare supplier prices for an ingredient")
    ingredient_id = choose("Ingredient", ingredient_options(), "price_ing")
    if ingredient_id:
        table(db.supplier_prices(ingredient_id), "This ingredient has never been delivered.")


def report_never_ordered():
    st.subheader("Menu items never ordered")
    table(db.never_ordered(), "Every menu item has been ordered at least once.")


# ============================================================================
# Manager changes
# ============================================================================

def manage_menu():
    st.subheader("Menu items")
    add, price, remove, view = st.tabs(["Add dish", "Change price", "Remove dish", "All dishes"])
    with add:
        with st.form("add_dish"):
            name = st.text_input("Name")
            category = st.selectbox("Category", db.CATEGORIES)
            price_in = st.number_input("Price ($)", min_value=0.01, value=10.0,
                                       step=0.5, format="%.2f")
            if st.form_submit_button("Add dish"):
                run(db.add_menu_item, name, category, price_in,
                    success=lambda _id: f"Added {name.strip()} to the menu. "
                                        "Add its recipe under 'Manage: recipes'.")
    with price:
        items = {m["item_id"]: m for m in db.list_menu_items()}
        item_id = choose("Dish", menu_options(), "price_item")
        if item_id:
            with st.form("change_price"):
                new_price = st.number_input("New price ($)", min_value=0.01,
                                            value=float(items[item_id]["price"]),
                                            step=0.25, format="%.2f")
                st.caption("Past orders keep the price they were charged.")
                if st.form_submit_button("Save price"):
                    run(db.update_price, item_id, new_price,
                        success=f"Price updated to ${new_price:.2f}.")
    with remove:
        item_id = choose("Dish", menu_options(), "remove_item")
        st.caption("Dishes that appear on past orders can't be deleted; "
                   "mark them unavailable instead.")
        if item_id and st.button("Delete dish"):
            run(db.delete_menu_item, item_id, success="Dish deleted.")
    with view:
        table(db.menu_table())


def manage_recipes():
    st.subheader("Recipes")
    item_id = choose("Dish", menu_options(), "recipe_item")
    if not item_id:
        return
    table(db.recipe(item_id), "This dish has no recipe yet.")
    c1, c2 = st.columns(2)
    with c1:
        with st.form("recipe_set"):
            st.markdown("**Add or change an ingredient**")
            ingredient_id = choose("Ingredient", ingredient_options(), "recipe_ing")
            qty = st.number_input("Amount per serving", min_value=0.01, value=0.25,
                                  step=0.05, format="%.2f")
            if st.form_submit_button("Save ingredient") and ingredient_id:
                run(db.set_recipe_line, item_id, ingredient_id, qty,
                    success="Recipe updated.")
    with c2:
        lines = {r["ingredient_id"]: f"{r['name']} ({r['qty_used']:g} {r['unit']})"
                 for r in db.recipe_ingredients(item_id)}
        with st.form("recipe_remove"):
            st.markdown("**Remove an ingredient**")
            ingredient_id = choose("Ingredient", lines, "recipe_rm",
                                   empty="Nothing to remove.")
            if st.form_submit_button("Remove ingredient") and ingredient_id:
                run(db.remove_recipe_line, item_id, ingredient_id,
                    success="Ingredient removed from the recipe.")


def manage_employees():
    st.subheader("Employees")
    hire, status, view = st.tabs(["Hire", "Activate or deactivate", "All employees"])
    with hire:
        with st.form("hire"):
            name = st.text_input("Name")
            role = st.selectbox("Role", db.ROLES)
            wage = st.number_input("Hourly wage ($)", min_value=0.0, value=16.0,
                                   step=0.25, format="%.2f")
            hired = st.date_input("Hire date", date.today())
            if st.form_submit_button("Hire"):
                run(db.hire_employee, name, role, wage, hired,
                    success=lambda _id: f"Hired {name.strip()} as a {role}.")
    with status:
        people = {e["employee_id"]: f"{e['name']} · {e['role']} · "
                                    f"{'active' if e['is_active'] else 'inactive'}"
                  for e in db.list_employees(active_only=False)}
        employee_id = choose("Employee", people, "status_emp")
        if employee_id:
            with st.form("emp_status"):
                active = st.radio("Status", ["Active", "Inactive"], horizontal=True)
                if st.form_submit_button("Save"):
                    run(db.set_employee_active, employee_id, active == "Active",
                        success=f"Employee marked {active.lower()}.")
    with view:
        table(db.employee_table())


def manage_suppliers():
    st.subheader("Suppliers")
    add, remove, view = st.tabs(["Add supplier", "Remove supplier", "All suppliers"])
    with add:
        with st.form("add_supplier"):
            name = st.text_input("Name")
            phone = st.text_input("Phone (optional)")
            email = st.text_input("Email (optional)")
            if st.form_submit_button("Add supplier"):
                run(db.add_supplier, name, phone, email,
                    success=lambda _id: f"Added supplier {name.strip()}.")
    with remove:
        supplier_id = choose("Supplier", supplier_options(), "rm_supplier")
        st.caption("Suppliers with delivery records can't be deleted.")
        if supplier_id and st.button("Delete supplier"):
            run(db.delete_supplier, supplier_id, success="Supplier deleted.")
    with view:
        table(db.supplier_table())


def manage_ingredients():
    st.subheader("Ingredients")
    add, level, view = st.tabs(["Add ingredient", "Reorder level", "Stock status"])
    with add:
        with st.form("add_ing"):
            name = st.text_input("Name")
            unit = st.text_input("Unit", placeholder="lb, qt, each, bunch")
            reorder = st.number_input("Reorder level", min_value=0.0, value=5.0, step=1.0)
            st.caption("Stock starts at 0; log a delivery to add stock.")
            if st.form_submit_button("Add ingredient"):
                run(db.add_ingredient, name, unit, reorder,
                    success=lambda _id: f"Added ingredient {name.strip()}.")
    with level:
        ings = {i["ingredient_id"]: i for i in db.list_ingredients()}
        ingredient_id = choose("Ingredient", ingredient_options(), "level_ing")
        if ingredient_id:
            with st.form("reorder"):
                new_level = st.number_input("New reorder level", min_value=0.0,
                                            value=float(ings[ingredient_id]["reorder_level"]),
                                            step=1.0)
                if st.form_submit_button("Save"):
                    run(db.set_reorder_level, ingredient_id, new_level,
                        success="Reorder level updated.")
    with view:
        table(db.stock_status())


# ============================================================================
# Browse
# ============================================================================

def browse_data():
    st.subheader("Browse data")
    label = st.selectbox("Table or view", list(db.BROWSABLE))
    df = db.browse(label)
    st.caption(f"{len(df)} rows. Click a column header to sort.")
    table(df, "This table is empty.")


# ============================================================================
# Menu
# ============================================================================

PAGES = {
    "Server": {
        "Active orders and bills": server_active_orders,
        "Open a new order": server_open_order,
        "Add an item to an order": server_add_item,
        "Change or remove an item": server_change_item,
        "Mark an order served": server_mark_served,
        "Record a payment": server_payment,
        "Reassign an order": server_reassign,
        "Void an order": server_void,
    },
    "Chef": {
        "Ingredient stock": chef_stock,
        "Log a delivery": chef_delivery,
        "Which dishes can be made": chef_kitchen_status,
        "Take a dish on or off the menu": chef_availability,
        "View a recipe": chef_recipe,
    },
    "Manager": {
        "Report: sales summary": report_sales,
        "Report: daily money in and out": report_ledger,
        "Report: server performance": report_servers,
        "Report: top sellers": report_top_sellers,
        "Report: dish cost and margin": report_margins,
        "Report: supplier spending": report_supplier_spending,
        "Report: supplier price comparison": report_supplier_prices,
        "Report: items never ordered": report_never_ordered,
        "Manage: menu items": manage_menu,
        "Manage: recipes": manage_recipes,
        "Manage: employees": manage_employees,
        "Manage: suppliers": manage_suppliers,
        "Manage: ingredients": manage_ingredients,
    },
    "Browse data": {
        "Browse tables and views": browse_data,
    },
}


def main():
    st.sidebar.title("Dining Archiver")
    role = st.sidebar.radio("Role", list(PAGES))
    action = st.sidebar.selectbox("Action", list(PAGES[role]), key=f"action_{role}")

    st.title(role)
    if not db.DB_PATH.exists():
        st.error("Database not found. Run 'python scripts/reset_db.py' and refresh.")
        st.stop()

    show_flash()
    try:
        PAGES[role][action]()
    except db.DBError as err:
        st.error(str(err))


main()