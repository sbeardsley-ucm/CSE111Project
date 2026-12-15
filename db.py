"""
Database layer for the Comprehensive Dining Archiver.

Every SQL statement in the application lives in this file. The interface
(app.py) only calls these functions, so the database stays hidden from the
user. All user input reaches SQLite through "?" placeholders, never by
building SQL strings out of user values.
"""

import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent / "database" / "Checkpoint2-dbase.sqlite3"

ACTIVE_STATUSES = ("open", "served")
CATEGORIES = ["appetizer", "entree", "dessert", "drink"]
ROLES = ["server", "chef", "manager"]
PAYMENT_METHODS = ["cash", "card", "gift_card"]

# Tables and views the "Browse data" page may show. Table names cannot be
# passed as "?" parameters, so only names in this list are ever queried.
BROWSABLE = {
    "Employees": "Employee",
    "Menu items": "MenuItem",
    "Ingredients": "Ingredient",
    "Suppliers": "Supplier",
    "Orders": "Orders",
    "Order items": "OrderItem",
    "Payments": "Payment",
    "Recipes": "MenuItemIngredient",
    "Deliveries": "Delivery",
    "View: dish cost": "View_DishCost",
    "View: ingredient stock status": "v_IngredientStockStatus",
}


class DBError(Exception):
    """An error with a message that is safe to show to the user."""


# ----------------------------------------------------------------------------
# Connection helpers
# ----------------------------------------------------------------------------

def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _connect():
    if not DB_PATH.exists():
        raise DBError(
            f"Database file not found at {DB_PATH}. "
            "Run 'python scripts/reset_db.py' to create it."
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _friendly(err, fk_message=None):
    """Turn a SQLite constraint error into a message a user can act on."""
    text = str(err)
    if "FOREIGN KEY constraint failed" in text:
        return fk_message or (
            "This record is still used by other records, so it can't be "
            "removed or changed."
        )
    if "UNIQUE constraint failed: OrderItem" in text:
        return ("That item is already on this order. Use 'Change or remove "
                "an item' to change its quantity.")
    if "UNIQUE constraint failed: MenuItemIngredient" in text:
        return "That ingredient is already in this recipe."
    if "UNIQUE constraint failed" in text:
        column = text.split(".")[-1]
        return f"Another record already has that {column.replace('_', ' ')}."
    if "NOT NULL constraint failed" in text:
        column = text.split(".")[-1]
        return f"{column.replace('_', ' ').capitalize()} is required."
    if "CHECK constraint failed" in text:
        return ("That value isn't allowed. Check for negative numbers, a "
                "zero quantity or price, or an invalid choice.")
    return f"The database rejected this change ({text})."


@contextmanager
def _transaction(fk_message=None):
    """Open a connection, commit on success, roll back on any error."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except sqlite3.IntegrityError as err:
        conn.rollback()
        raise DBError(_friendly(err, fk_message)) from err
    except sqlite3.Error as err:
        conn.rollback()
        raise DBError(f"Database error: {err}") from err
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _df(sql, params=()):
    """Run a SELECT and return the result as a DataFrame."""
    with closing(_connect()) as conn:
        try:
            return pd.read_sql_query(sql, conn, params=params)
        except (sqlite3.Error, pd.errors.DatabaseError) as err:
            raise DBError(f"Database error: {err}") from err


def _rows(sql, params=()):
    """Run a SELECT and return the result as a list of dicts."""
    with closing(_connect()) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _clean(text):
    """Strip text input; empty strings become NULL."""
    text = (text or "").strip()
    return text or None


# ----------------------------------------------------------------------------
# Lookups used to fill dropdowns
# ----------------------------------------------------------------------------

def list_employees(role=None, active_only=True):
    return _rows(
        """
        SELECT employee_id, name, role, is_active
        FROM Employee
        WHERE (? IS NULL OR role = ?)
          AND (? = 0 OR is_active = 1)
        ORDER BY name
        """,
        (role, role, 1 if active_only else 0),
    )


def list_menu_items(available_only=False):
    return _rows(
        """
        SELECT item_id, name, category, price, is_available
        FROM MenuItem
        WHERE (? = 0 OR is_available = 1)
        ORDER BY category, name
        """,
        (1 if available_only else 0,),
    )


def list_ingredients():
    return _rows(
        """
        SELECT ingredient_id, name, unit, stock_qty, reorder_level
        FROM Ingredient
        ORDER BY name
        """
    )


def list_suppliers():
    return _rows("SELECT supplier_id, name, phone, email FROM Supplier ORDER BY name")


def list_orders(statuses=ACTIVE_STATUSES):
    """Orders with the given statuses, with server name, bill total and amount paid."""
    marks = ",".join("?" for _ in statuses)   # placeholders only, never values
    return _rows(
        f"""
        SELECT O.order_id, O.table_number, E.name AS server, O.employee_id,
               O.status, O.opened_at,
               ROUND(COALESCE((SELECT SUM(quantity * unit_price) FROM OrderItem
                               WHERE order_id = O.order_id), 0), 2) AS total,
               ROUND(COALESCE((SELECT SUM(amount) FROM Payment
                               WHERE order_id = O.order_id), 0), 2) AS paid
        FROM Orders O
        JOIN Employee E ON O.employee_id = E.employee_id
        WHERE O.status IN ({marks})
        ORDER BY O.opened_at, O.order_id
        """,
        tuple(statuses),
    )


def order_items(order_id):
    return _rows(
        """
        SELECT OI.item_id, M.name, OI.quantity, OI.unit_price
        FROM OrderItem OI
        JOIN MenuItem M ON OI.item_id = M.item_id
        WHERE OI.order_id = ?
        ORDER BY M.name
        """,
        (order_id,),
    )


def activity_date_range():
    """Earliest and latest dates with any orders, payments or deliveries."""
    row = _rows(
        """
        SELECT MIN(d) AS lo, MAX(d) AS hi FROM (
            SELECT DATE(opened_at)   AS d FROM Orders
            UNION SELECT DATE(paid_at)     FROM Payment
            UNION SELECT DATE(received_at) FROM Delivery
        )
        """
    )[0]
    today = date.today()
    lo = date.fromisoformat(row["lo"]) if row["lo"] else today
    hi = date.fromisoformat(row["hi"]) if row["hi"] else today
    return lo, max(hi, today)


# ----------------------------------------------------------------------------
# Server operations
# ----------------------------------------------------------------------------

def _require_active_order(conn, order_id):
    order = conn.execute(
        "SELECT order_id, status, table_number, employee_id FROM Orders WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    if order is None:
        raise DBError(f"Order #{order_id} does not exist.")
    if order["status"] not in ACTIVE_STATUSES:
        raise DBError(f"Order #{order_id} is already {order['status']} and can't be changed.")
    return order


def _balance(conn, order_id):
    total = conn.execute(
        "SELECT COALESCE(SUM(quantity * unit_price), 0) FROM OrderItem WHERE order_id = ?",
        (order_id,),
    ).fetchone()[0]
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM Payment WHERE order_id = ?",
        (order_id,),
    ).fetchone()[0]
    return round(total, 2), round(paid, 2)


def order_bill(order_id):
    """Line items of one order with line totals."""
    return _df(
        """
        SELECT M.name AS item, M.category, OI.quantity, OI.unit_price,
               ROUND(OI.quantity * OI.unit_price, 2) AS line_total, OI.notes
        FROM OrderItem OI
        JOIN MenuItem M ON OI.item_id = M.item_id
        WHERE OI.order_id = ?
        ORDER BY M.category, M.name
        """,
        (order_id,),
    )


def order_balance(order_id):
    with closing(_connect()) as conn:
        total, paid = _balance(conn, order_id)
    return {"total": total, "paid": paid, "remaining": round(max(total - paid, 0), 2)}


def open_order(employee_id, table_number):
    """Start a new order. A table can have only one active order at a time."""
    with _transaction() as conn:
        busy = conn.execute(
            "SELECT order_id FROM Orders WHERE table_number = ? AND status IN (?, ?)",
            (table_number, *ACTIVE_STATUSES),
        ).fetchone()
        if busy:
            raise DBError(f"Table {table_number} already has an active order (#{busy[0]}).")
        cur = conn.execute(
            "INSERT INTO Orders (employee_id, table_number, opened_at, status) "
            "VALUES (?, ?, ?, 'open')",
            (employee_id, table_number, _now()),
        )
        return cur.lastrowid


def add_order_item(order_id, item_id, quantity, notes=""):
    """Add a dish at its current menu price. The trigger then uses up ingredients."""
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        item = conn.execute(
            "SELECT name, is_available FROM MenuItem WHERE item_id = ?", (item_id,)
        ).fetchone()
        if item is None:
            raise DBError("That menu item does not exist.")
        if not item["is_available"]:
            raise DBError(f"{item['name']} is currently unavailable.")
        short = conn.execute(
            """
            SELECT I.name
            FROM MenuItemIngredient MI
            JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
            WHERE MI.item_id = ? AND I.stock_qty < MI.qty_used * ?
            """,
            (item_id, quantity),
        ).fetchall()
        if short:
            names = ", ".join(r["name"] for r in short)
            raise DBError(f"Not enough stock to make {quantity} x {item['name']} (short on: {names}).")
        conn.execute(
            """
            INSERT INTO OrderItem (order_id, item_id, quantity, unit_price, notes)
            SELECT ?, item_id, ?, price, ? FROM MenuItem WHERE item_id = ?
            """,
            (order_id, quantity, _clean(notes), item_id),
        )
        return item["name"]


def update_item_quantity(order_id, item_id, quantity):
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        cur = conn.execute(
            "UPDATE OrderItem SET quantity = ? WHERE order_id = ? AND item_id = ?",
            (quantity, order_id, item_id),
        )
        if cur.rowcount == 0:
            raise DBError("That item is not on this order.")


def remove_order_item(order_id, item_id):
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        cur = conn.execute(
            "DELETE FROM OrderItem WHERE order_id = ? AND item_id = ?",
            (order_id, item_id),
        )
        if cur.rowcount == 0:
            raise DBError("That item is not on this order.")


def mark_served(order_id):
    with _transaction() as conn:
        order = _require_active_order(conn, order_id)
        if order["status"] != "open":
            raise DBError(f"Order #{order_id} is already served.")
        conn.execute("UPDATE Orders SET status = 'served' WHERE order_id = ?", (order_id,))


def record_payment(order_id, amount, method, tip=0.0):
    """Record a payment. When the bill is fully paid, the order is closed."""
    amount, tip = round(float(amount), 2), round(float(tip), 2)
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        total, paid = _balance(conn, order_id)
        if total <= 0:
            raise DBError("This order has no items to pay for.")
        remaining = round(total - paid, 2)
        if amount > remaining + 0.005:
            raise DBError(f"Amount is more than the remaining balance of ${remaining:.2f}.")
        now = _now()
        cur = conn.execute(
            "INSERT INTO Payment (order_id, amount, method, tip, paid_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, amount, method, tip, now),
        )
        left = round(remaining - amount, 2)
        closed = left <= 0.005
        if closed:
            conn.execute(
                "UPDATE Orders SET status = 'paid', closed_at = ? WHERE order_id = ?",
                (now, order_id),
            )
        return {"payment_id": cur.lastrowid, "closed": closed, "remaining": max(left, 0)}


def reassign_order(order_id, employee_id):
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        conn.execute("UPDATE Orders SET employee_id = ? WHERE order_id = ?", (employee_id, order_id))


def void_order(order_id):
    with _transaction() as conn:
        _require_active_order(conn, order_id)
        has_payment = conn.execute(
            "SELECT 1 FROM Payment WHERE order_id = ? LIMIT 1", (order_id,)
        ).fetchone()
        if has_payment:
            raise DBError("This order already has a payment, so it can't be voided.")
        conn.execute(
            "UPDATE Orders SET status = 'voided', closed_at = ? WHERE order_id = ?",
            (_now(), order_id),
        )


# ----------------------------------------------------------------------------
# Chef operations
# ----------------------------------------------------------------------------

def stock_status(problems_only=False):
    """Every ingredient labeled OUT, LOW or OK (uses the stock status view)."""
    return _df(
        """
        SELECT ingredient_name AS ingredient, stock_status AS status,
               stock_qty, reorder_level, unit, dishes_using
        FROM v_IngredientStockStatus
        WHERE (? = 0 OR stock_status <> 'OK')
        ORDER BY CASE stock_status WHEN 'OUT' THEN 0 WHEN 'LOW' THEN 1 ELSE 2 END,
                 stock_qty - reorder_level, ingredient_name
        """,
        (1 if problems_only else 0,),
    )


def log_delivery(supplier_id, ingredient_id, quantity, unit_cost):
    """Insert a delivery. The trigger raises stock and may re-enable dishes."""
    with _transaction() as conn:
        before = {r[0] for r in conn.execute("SELECT item_id FROM MenuItem WHERE is_available = 1")}
        conn.execute(
            "INSERT INTO Delivery (supplier_id, ingredient_id, quantity, unit_cost, received_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (supplier_id, ingredient_id, quantity, unit_cost, _now()),
        )
        ing = conn.execute(
            "SELECT name, stock_qty, unit FROM Ingredient WHERE ingredient_id = ?",
            (ingredient_id,),
        ).fetchone()
        reenabled = [
            r["name"]
            for r in conn.execute("SELECT item_id, name FROM MenuItem WHERE is_available = 1")
            if r["item_id"] not in before
        ]
        return {"ingredient": ing["name"], "stock": ing["stock_qty"],
                "unit": ing["unit"], "reenabled": reenabled}


def kitchen_status():
    """Each dish labeled by whether the kitchen can make it right now."""
    return _df(
        """
        SELECT M.name AS dish, M.category,
               CASE WHEN M.is_available = 1 THEN 'yes' ELSE 'no' END AS on_menu,
               CASE
                   WHEN EXISTS (SELECT 1 FROM MenuItemIngredient MI
                                JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
                                WHERE MI.item_id = M.item_id AND I.stock_qty < MI.qty_used)
                        THEN 'Cannot make'
                   WHEN EXISTS (SELECT 1 FROM MenuItemIngredient MI
                                JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
                                WHERE MI.item_id = M.item_id AND I.stock_qty <= I.reorder_level)
                        THEN 'Low ingredient'
                   WHEN NOT EXISTS (SELECT 1 FROM MenuItemIngredient MI
                                    WHERE MI.item_id = M.item_id)
                        THEN 'No recipe'
                   ELSE 'Ready'
               END AS kitchen_status,
               COALESCE((SELECT GROUP_CONCAT(I.name, ', ')
                         FROM MenuItemIngredient MI
                         JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
                         WHERE MI.item_id = M.item_id
                           AND I.stock_qty <= I.reorder_level), '') AS low_ingredients
        FROM MenuItem M
        ORDER BY M.category, M.name
        """
    )


def set_item_availability(item_id, available):
    with _transaction() as conn:
        conn.execute(
            "UPDATE MenuItem SET is_available = ? WHERE item_id = ?",
            (1 if available else 0, item_id),
        )


def recipe(item_id):
    """Ingredients of one dish, with cost per serving from average delivery cost."""
    return _df(
        """
        SELECT I.name AS ingredient, MI.qty_used, I.unit, I.stock_qty,
               ROUND(MI.qty_used * COALESCE(
                   (SELECT AVG(unit_cost) FROM Delivery D
                    WHERE D.ingredient_id = I.ingredient_id), 0), 2) AS cost_per_serving
        FROM MenuItemIngredient MI
        JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
        WHERE MI.item_id = ?
        ORDER BY I.name
        """,
        (item_id,),
    )


# ----------------------------------------------------------------------------
# Manager reports
# ----------------------------------------------------------------------------

def sales_summary(start, end):
    return _rows(
        """
        SELECT COUNT(*)                         AS payments,
               COUNT(DISTINCT order_id)         AS orders,
               ROUND(COALESCE(SUM(amount), 0), 2) AS revenue,
               ROUND(COALESCE(SUM(tip), 0), 2)    AS tips,
               ROUND(COALESCE(AVG(amount), 0), 2) AS avg_payment
        FROM Payment
        WHERE DATE(paid_at) BETWEEN ? AND ?
        """,
        (start, end),
    )[0]


def sales_by_method(start, end):
    return _df(
        """
        SELECT method, COUNT(*) AS payments,
               ROUND(SUM(amount), 2) AS revenue, ROUND(SUM(tip), 2) AS tips
        FROM Payment
        WHERE DATE(paid_at) BETWEEN ? AND ?
        GROUP BY method
        ORDER BY revenue DESC
        """,
        (start, end),
    )


def daily_ledger(start, end):
    """Money in (sales) and money out (deliveries) per day: two CTEs and a UNION."""
    return _df(
        """
        WITH DailySales AS (
            SELECT DATE(paid_at) AS day, SUM(amount) AS total
            FROM Payment
            WHERE DATE(paid_at) BETWEEN ? AND ?
            GROUP BY DATE(paid_at)
        ),
        DailySupplyCost AS (
            SELECT DATE(received_at) AS day, SUM(quantity * unit_cost) AS total
            FROM Delivery
            WHERE DATE(received_at) BETWEEN ? AND ?
            GROUP BY DATE(received_at)
        )
        SELECT day, 'sales' AS entry_type, ROUND(total, 2) AS amount FROM DailySales
        UNION
        SELECT day, 'supply cost' AS entry_type, ROUND(total, 2) AS amount FROM DailySupplyCost
        ORDER BY day, entry_type
        """,
        (start, end, start, end),
    )


def server_performance(start, end, min_orders):
    """Orders, sales and tips per server, keeping servers with at least min_orders."""
    return _df(
        """
        WITH OrderTotals AS (
            SELECT order_id, SUM(quantity * unit_price) AS total
            FROM OrderItem
            GROUP BY order_id
        )
        SELECT E.name AS server,
               CASE WHEN E.is_active = 1 THEN 'yes' ELSE 'no' END AS active,
               COUNT(O.order_id) AS orders,
               SUM(CASE WHEN O.status = 'paid' THEN 1 ELSE 0 END) AS paid_orders,
               ROUND(COALESCE(SUM(CASE WHEN O.status = 'paid' THEN T.total END), 0), 2) AS sales,
               ROUND(AVG(CASE WHEN O.status = 'paid' THEN T.total END), 2) AS avg_check,
               ROUND(COALESCE((SELECT SUM(P.tip)
                               FROM Payment P
                               JOIN Orders O2 ON P.order_id = O2.order_id
                               WHERE O2.employee_id = E.employee_id
                                 AND DATE(P.paid_at) BETWEEN ? AND ?), 0), 2) AS tips
        FROM Employee E
        LEFT JOIN Orders O
               ON O.employee_id = E.employee_id
              AND O.status <> 'voided'
              AND DATE(O.opened_at) BETWEEN ? AND ?
        LEFT JOIN OrderTotals T ON T.order_id = O.order_id
        WHERE E.role = 'server'
        GROUP BY E.employee_id, E.name, E.is_active
        HAVING COUNT(O.order_id) >= ?
        ORDER BY sales DESC, orders DESC
        """,
        (start, end, start, end, min_orders),
    )


def top_sellers(top_n):
    """Best sellers in each category by units sold (window function DENSE_RANK)."""
    return _df(
        """
        WITH ItemSales AS (
            SELECT M.category, M.name,
                   SUM(OI.quantity) AS units_sold,
                   ROUND(SUM(OI.quantity * OI.unit_price), 2) AS revenue
            FROM MenuItem M
            JOIN OrderItem OI ON M.item_id = OI.item_id
            JOIN Orders O ON OI.order_id = O.order_id
            WHERE O.status <> 'voided'
            GROUP BY M.item_id, M.category, M.name
        ),
        Ranked AS (
            SELECT category, name, units_sold, revenue,
                   DENSE_RANK() OVER (PARTITION BY category
                                      ORDER BY units_sold DESC) AS rank_in_category
            FROM ItemSales
        )
        SELECT category, rank_in_category, name, units_sold, revenue
        FROM Ranked
        WHERE rank_in_category <= ?
        ORDER BY category, rank_in_category, name
        """,
        (top_n,),
    )


def dish_margins(category=None):
    """Price, ingredient cost and margin per dish (uses the dish cost view)."""
    return _df(
        """
        SELECT name AS dish, category, price, ingredient_cost, margin,
               ROUND(100.0 * margin / price, 1) AS margin_pct
        FROM View_DishCost
        WHERE (? IS NULL OR category = ?)
        ORDER BY margin DESC
        """,
        (category, category),
    )


def supplier_spending(start, end, min_spent):
    return _df(
        """
        SELECT S.name AS supplier,
               COUNT(D.delivery_id) AS deliveries,
               COUNT(DISTINCT D.ingredient_id) AS ingredients,
               ROUND(SUM(D.quantity * D.unit_cost), 2) AS total_spent,
               MAX(D.received_at) AS last_delivery
        FROM Supplier S
        JOIN Delivery D ON S.supplier_id = D.supplier_id
        WHERE DATE(D.received_at) BETWEEN ? AND ?
        GROUP BY S.supplier_id, S.name
        HAVING SUM(D.quantity * D.unit_cost) >= ?
        ORDER BY total_spent DESC
        """,
        (start, end, min_spent),
    )


def supplier_prices(ingredient_id):
    """How each supplier has charged for one ingredient."""
    return _df(
        """
        SELECT S.name AS supplier,
               COUNT(*) AS deliveries,
               SUM(D.quantity) AS total_quantity,
               ROUND(AVG(D.unit_cost), 2) AS avg_unit_cost,
               MIN(D.unit_cost) AS lowest,
               MAX(D.unit_cost) AS highest,
               MAX(D.received_at) AS last_delivery
        FROM Delivery D
        JOIN Supplier S ON D.supplier_id = S.supplier_id
        WHERE D.ingredient_id = ?
        GROUP BY S.supplier_id, S.name
        ORDER BY avg_unit_cost
        """,
        (ingredient_id,),
    )


def never_ordered():
    """Menu items that have never appeared on an order (LEFT JOIN, keep NULLs)."""
    return _df(
        """
        SELECT M.name AS dish, M.category, M.price,
               CASE WHEN M.is_available = 1 THEN 'yes' ELSE 'no' END AS on_menu
        FROM MenuItem M
        LEFT JOIN OrderItem OI ON M.item_id = OI.item_id
        WHERE OI.order_id IS NULL
        ORDER BY M.category, M.name
        """
    )


# ----------------------------------------------------------------------------
# Manager changes
# ----------------------------------------------------------------------------

def menu_table():
    return _df(
        """
        SELECT M.item_id, M.name, M.category, M.price,
               CASE WHEN M.is_available = 1 THEN 'yes' ELSE 'no' END AS on_menu,
               (SELECT COUNT(*) FROM MenuItemIngredient MI WHERE MI.item_id = M.item_id) AS recipe_ingredients,
               (SELECT COALESCE(SUM(quantity), 0) FROM OrderItem OI WHERE OI.item_id = M.item_id) AS units_sold
        FROM MenuItem M
        ORDER BY M.category, M.name
        """
    )


def add_menu_item(name, category, price):
    name = _clean(name)
    if not name:
        raise DBError("Enter a name for the dish.")
    with _transaction() as conn:
        cur = conn.execute(
            "INSERT INTO MenuItem (name, category, price) VALUES (?, ?, ?)",
            (name, category, round(float(price), 2)),
        )
        return cur.lastrowid


def update_price(item_id, price):
    with _transaction() as conn:
        conn.execute("UPDATE MenuItem SET price = ? WHERE item_id = ?",
                     (round(float(price), 2), item_id))


def delete_menu_item(item_id):
    msg = ("This dish appears on past orders, so it can't be deleted. "
           "Mark it unavailable instead.")
    with _transaction(fk_message=msg) as conn:
        conn.execute("DELETE FROM MenuItem WHERE item_id = ?", (item_id,))


def set_recipe_line(item_id, ingredient_id, qty_used):
    """Add an ingredient to a recipe, or change its amount if already there."""
    with _transaction() as conn:
        conn.execute(
            """
            INSERT INTO MenuItemIngredient (item_id, ingredient_id, qty_used)
            VALUES (?, ?, ?)
            ON CONFLICT (item_id, ingredient_id) DO UPDATE SET qty_used = excluded.qty_used
            """,
            (item_id, ingredient_id, qty_used),
        )


def remove_recipe_line(item_id, ingredient_id):
    with _transaction() as conn:
        conn.execute(
            "DELETE FROM MenuItemIngredient WHERE item_id = ? AND ingredient_id = ?",
            (item_id, ingredient_id),
        )


def recipe_ingredients(item_id):
    return _rows(
        """
        SELECT I.ingredient_id, I.name, I.unit, MI.qty_used
        FROM MenuItemIngredient MI
        JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
        WHERE MI.item_id = ?
        ORDER BY I.name
        """,
        (item_id,),
    )


def employee_table():
    return _df(
        """
        SELECT E.employee_id, E.name, E.role, E.hourly_wage, E.hire_date,
               CASE WHEN E.is_active = 1 THEN 'yes' ELSE 'no' END AS active,
               COUNT(O.order_id) AS orders_handled
        FROM Employee E
        LEFT JOIN Orders O ON E.employee_id = O.employee_id
        GROUP BY E.employee_id
        ORDER BY E.is_active DESC, E.role, E.name
        """
    )


def hire_employee(name, role, hourly_wage, hire_date):
    name = _clean(name)
    if not name:
        raise DBError("Enter the employee's name.")
    with _transaction() as conn:
        cur = conn.execute(
            "INSERT INTO Employee (name, role, hourly_wage, hire_date) VALUES (?, ?, ?, ?)",
            (name, role, round(float(hourly_wage), 2), str(hire_date)),
        )
        return cur.lastrowid


def set_employee_active(employee_id, active):
    with _transaction() as conn:
        if not active:
            busy = conn.execute(
                "SELECT COUNT(*) FROM Orders WHERE employee_id = ? AND status IN (?, ?)",
                (employee_id, *ACTIVE_STATUSES),
            ).fetchone()[0]
            if busy:
                raise DBError(f"This employee still has {busy} active order(s). "
                              "Reassign them first.")
        conn.execute("UPDATE Employee SET is_active = ? WHERE employee_id = ?",
                     (1 if active else 0, employee_id))


def supplier_table():
    return _df(
        """
        SELECT S.supplier_id, S.name, S.phone, S.email,
               COUNT(D.delivery_id) AS deliveries
        FROM Supplier S
        LEFT JOIN Delivery D ON S.supplier_id = D.supplier_id
        GROUP BY S.supplier_id
        ORDER BY S.name
        """
    )


def add_supplier(name, phone, email):
    name = _clean(name)
    if not name:
        raise DBError("Enter the supplier's name.")
    with _transaction() as conn:
        cur = conn.execute(
            "INSERT INTO Supplier (name, phone, email) VALUES (?, ?, ?)",
            (name, _clean(phone), _clean(email)),
        )
        return cur.lastrowid


def delete_supplier(supplier_id):
    msg = ("This supplier has delivery records, so it can't be deleted. "
           "Delivery history is kept for the finance reports.")
    with _transaction(fk_message=msg) as conn:
        conn.execute("DELETE FROM Supplier WHERE supplier_id = ?", (supplier_id,))


def add_ingredient(name, unit, reorder_level):
    name, unit = _clean(name), _clean(unit)
    if not name or not unit:
        raise DBError("Enter both a name and a unit (for example lb, qt, each).")
    with _transaction() as conn:
        cur = conn.execute(
            "INSERT INTO Ingredient (name, unit, reorder_level) VALUES (?, ?, ?)",
            (name, unit, reorder_level),
        )
        return cur.lastrowid


def set_reorder_level(ingredient_id, level):
    with _transaction() as conn:
        conn.execute("UPDATE Ingredient SET reorder_level = ? WHERE ingredient_id = ?",
                     (level, ingredient_id))


# ----------------------------------------------------------------------------
# Browse
# ----------------------------------------------------------------------------

def browse(label):
    """Show a whole table or view. Only names in BROWSABLE are allowed."""
    if label not in BROWSABLE:
        raise DBError("Unknown table.")
    return _df(f"SELECT * FROM {BROWSABLE[label]}")