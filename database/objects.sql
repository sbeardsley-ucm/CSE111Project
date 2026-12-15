-- ============================================================================
-- Comprehensive Dining Archiver: triggers and views
-- Run AFTER seed.sql. If these existed while the seed loaded, every seeded
-- order item would lower stock and every seeded delivery would raise it.
-- ============================================================================

PRAGMA foreign_keys = ON;

-- ----------------------------------------------------------------------------
-- Trigger 1: restock on delivery
-- Adds the delivered quantity to the ingredient's stock, then makes available
-- again any unavailable dish that uses this ingredient and now has enough of
-- every ingredient for at least one serving.
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_AfterDeliveryInsert;

CREATE TRIGGER trg_AfterDeliveryInsert
AFTER INSERT ON Delivery
FOR EACH ROW
BEGIN
    UPDATE Ingredient
    SET stock_qty = stock_qty + NEW.quantity
    WHERE ingredient_id = NEW.ingredient_id;

    UPDATE MenuItem
    SET is_available = 1
    WHERE is_available = 0
      AND item_id IN (SELECT item_id FROM MenuItemIngredient
                      WHERE ingredient_id = NEW.ingredient_id)
      AND NOT EXISTS (
          SELECT 1
          FROM MenuItemIngredient MI
          JOIN Ingredient I ON MI.ingredient_id = I.ingredient_id
          WHERE MI.item_id = MenuItem.item_id
            AND I.stock_qty < MI.qty_used
      );
END;

-- ----------------------------------------------------------------------------
-- Trigger 2: use ingredients when a dish is added to an order
-- Subtracts the recipe amounts (times the quantity ordered) from stock, then
-- marks unavailable any dish that no longer has enough of an ingredient.
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_OrderItem_UseIngredients;

CREATE TRIGGER trg_OrderItem_UseIngredients
AFTER INSERT ON OrderItem
FOR EACH ROW
BEGIN
    UPDATE Ingredient
    SET stock_qty = MAX(0, stock_qty - (
        SELECT MII.qty_used * NEW.quantity
        FROM MenuItemIngredient MII
        WHERE MII.item_id = NEW.item_id
          AND MII.ingredient_id = Ingredient.ingredient_id
    ))
    WHERE ingredient_id IN (
        SELECT ingredient_id FROM MenuItemIngredient WHERE item_id = NEW.item_id
    );

    UPDATE MenuItem
    SET is_available = 0
    WHERE is_available = 1
      AND EXISTS (
        SELECT 1
        FROM MenuItemIngredient MII
        JOIN Ingredient I ON MII.ingredient_id = I.ingredient_id
        WHERE MII.item_id = MenuItem.item_id
          AND I.stock_qty < MII.qty_used
      );
END;

-- ----------------------------------------------------------------------------
-- View 1: dish cost and margin
-- Ingredient cost per serving uses each ingredient's average delivery cost.
-- LEFT JOIN keeps dishes that have no recipe yet (cost 0).
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS View_DishCost;

CREATE VIEW View_DishCost AS
SELECT
    M.item_id,
    M.name,
    M.category,
    M.price,
    COUNT(MI.ingredient_id)                                                  AS recipe_ingredients,
    ROUND(COALESCE(SUM(MI.qty_used * COALESCE(C.avg_cost, 0)), 0), 2)           AS ingredient_cost,
    ROUND(M.price - COALESCE(SUM(MI.qty_used * COALESCE(C.avg_cost, 0)), 0), 2) AS margin
FROM MenuItem M
LEFT JOIN MenuItemIngredient MI ON M.item_id = MI.item_id
LEFT JOIN (
    SELECT ingredient_id, AVG(unit_cost) AS avg_cost
    FROM Delivery
    GROUP BY ingredient_id
) C ON MI.ingredient_id = C.ingredient_id
GROUP BY M.item_id, M.name, M.category, M.price;

-- ----------------------------------------------------------------------------
-- View 2: ingredient stock status
-- Labels each ingredient OUT, LOW, or OK and counts the dishes that use it.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS v_IngredientStockStatus;

CREATE VIEW v_IngredientStockStatus AS
SELECT
    I.ingredient_id,
    I.name AS ingredient_name,
    I.unit,
    I.stock_qty,
    I.reorder_level,
    CASE
        WHEN I.stock_qty = 0                THEN 'OUT'
        WHEN I.stock_qty <= I.reorder_level THEN 'LOW'
        ELSE 'OK'
    END AS stock_status,
    COUNT(MII.item_id) AS dishes_using
FROM Ingredient I
LEFT JOIN MenuItemIngredient MII ON I.ingredient_id = MII.ingredient_id
GROUP BY I.ingredient_id, I.name, I.unit, I.stock_qty, I.reorder_level;