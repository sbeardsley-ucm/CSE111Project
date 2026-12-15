PRAGMA foreign_keys = ON;

DROP VIEW IF EXISTS View_DishCost;
DROP VIEW IF EXISTS v_IngredientStockStatus;
DROP TRIGGER IF EXISTS trg_AfterDeliveryInsert;
DROP TRIGGER IF EXISTS trg_OrderItem_UseIngredients;

DROP TABLE IF EXISTS Delivery;
DROP TABLE IF EXISTS MenuItemIngredient;
DROP TABLE IF EXISTS Payment;
DROP TABLE IF EXISTS OrderItem;
DROP TABLE IF EXISTS Orders;
DROP TABLE IF EXISTS Supplier;
DROP TABLE IF EXISTS Ingredient;
DROP TABLE IF EXISTS MenuItem;
DROP TABLE IF EXISTS Employee;

CREATE TABLE Employee (
    employee_id  INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,
    role         TEXT    NOT NULL CHECK (role IN ('server', 'chef', 'manager')),
    hourly_wage  REAL    NOT NULL CHECK (hourly_wage >= 0),
    hire_date    TEXT    NOT NULL DEFAULT CURRENT_DATE,
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE MenuItem (
    item_id       INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL UNIQUE,
    category      TEXT    NOT NULL DEFAULT 'entree',
    price         REAL    NOT NULL CHECK (price > 0),
    is_available  INTEGER NOT NULL DEFAULT 1 CHECK (is_available IN (0, 1))
);

CREATE TABLE Ingredient (
    ingredient_id  INTEGER PRIMARY KEY,
    name           TEXT NOT NULL UNIQUE,
    unit           TEXT NOT NULL,
    stock_qty      REAL NOT NULL DEFAULT 0 CHECK (stock_qty >= 0),
    reorder_level  REAL NOT NULL DEFAULT 0 CHECK (reorder_level >= 0)
);

CREATE TABLE Supplier (
    supplier_id  INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    phone        TEXT UNIQUE,
    email        TEXT UNIQUE
);

CREATE TABLE Orders (
    order_id      INTEGER PRIMARY KEY,
    employee_id   INTEGER NOT NULL,
    table_number  INTEGER NOT NULL CHECK (table_number > 0),
    opened_at     TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_at     TEXT,
    status        TEXT    NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open', 'served', 'paid', 'voided')),
    CHECK (closed_at IS NULL OR closed_at >= opened_at),
    FOREIGN KEY (employee_id) REFERENCES Employee (employee_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE OrderItem (
    order_id    INTEGER NOT NULL,
    item_id     INTEGER NOT NULL,
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    unit_price  REAL    NOT NULL CHECK (unit_price >= 0),
    notes       TEXT,
    PRIMARY KEY (order_id, item_id),
    FOREIGN KEY (order_id) REFERENCES Orders (order_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (item_id) REFERENCES MenuItem (item_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE Payment (
    payment_id  INTEGER PRIMARY KEY,
    order_id    INTEGER NOT NULL,
    amount      REAL    NOT NULL CHECK (amount > 0),
    method      TEXT    NOT NULL CHECK (method IN ('cash', 'card', 'gift_card')),
    tip         REAL    NOT NULL DEFAULT 0 CHECK (tip >= 0),
    paid_at     TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES Orders (order_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE MenuItemIngredient (
    item_id        INTEGER NOT NULL,
    ingredient_id  INTEGER NOT NULL,
    qty_used       REAL    NOT NULL CHECK (qty_used > 0),
    PRIMARY KEY (item_id, ingredient_id),
    FOREIGN KEY (item_id) REFERENCES MenuItem (item_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    FOREIGN KEY (ingredient_id) REFERENCES Ingredient (ingredient_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE Delivery (
    delivery_id    INTEGER PRIMARY KEY,
    supplier_id    INTEGER NOT NULL,
    ingredient_id  INTEGER NOT NULL,
    quantity       REAL    NOT NULL CHECK (quantity > 0),
    unit_cost      REAL    NOT NULL CHECK (unit_cost >= 0),
    received_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (supplier_id) REFERENCES Supplier (supplier_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    FOREIGN KEY (ingredient_id) REFERENCES Ingredient (ingredient_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);