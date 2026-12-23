-- Sample transactions for the demo user. app/cli/seed_demo.py sets @demo_user_id first.
-- Dates are relative to today so the dashboard and the 6-month chart always have data.
INSERT INTO categories (user_id, name, type, icon) VALUES (@demo_user_id, 'Pets', 'Expense', '🐾');

SET @month = CAST(DATE_FORMAT(CURDATE(), '%Y-%m-01') AS DATE);

INSERT INTO transactions (user_id, category_id, title, amount, type, payment_method, txn_date)
SELECT @demo_user_id, c.id, s.title, s.amount + s.step * m.ago, c.type, s.payment_method,
       LEAST(DATE_ADD(DATE_SUB(@month, INTERVAL m.ago MONTH), INTERVAL s.day - 1 DAY), CURDATE())
  FROM (SELECT 0 AS ago UNION ALL SELECT 1 UNION ALL SELECT 2
        UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) m
 CROSS JOIN (
              SELECT 'Salary' AS category, 'Income' AS type, 'Monthly salary' AS title,
                     65000.00 AS amount, 0.00 AS step, 'Bank transfer' AS payment_method, 1 AS day
    UNION ALL SELECT 'Freelance',     'Income',  'Logo design',       8000.00, -900.00, 'UPI', 12
    UNION ALL SELECT 'Bills',         'Expense', 'Rent',             18000.00,    0.00, 'Bank transfer', 2
    UNION ALL SELECT 'Bills',         'Expense', 'Electricity',       1450.50,  120.25, 'UPI', 6
    UNION ALL SELECT 'Groceries',     'Expense', 'Weekly groceries',  3200.75,  -85.50, 'UPI', 5
    UNION ALL SELECT 'Food',          'Expense', 'Dinner with friends', 1180.00, 95.00, 'Card', 9
    UNION ALL SELECT 'Transport',     'Expense', 'Metro card',         600.00,    0.00, 'UPI', 3
    UNION ALL SELECT 'Shopping',      'Expense', 'Clothes',           2499.00,  310.00, 'Card', 15
    UNION ALL SELECT 'Entertainment', 'Expense', 'Movie night',        740.00,  -40.00, 'Card', 18
    UNION ALL SELECT 'Pets',          'Expense', 'Dog food',          1350.00,   25.00, 'Cash', 10
  ) s
  JOIN categories c ON c.name = s.category AND c.type = s.type
                   AND (c.user_id IS NULL OR c.user_id = @demo_user_id);
