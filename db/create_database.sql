-- Run once as a MySQL administrator, after changing the password:
--   mysql -u root -p < db/create_database.sql
-- Then put the same password in .env and run: python -m app.cli.migrate
CREATE DATABASE IF NOT EXISTS pennywise CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS pennywise_test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'pennywise'@'%' IDENTIFIED BY 'change-me';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES ON pennywise.* TO 'pennywise'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, DROP, REFERENCES ON pennywise_test.* TO 'pennywise'@'%';
