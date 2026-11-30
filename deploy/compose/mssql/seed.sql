-- Synthetic test data for the MS SQL driver tests (M7). No real data.
-- Run by seed.sh with sqlcmd variable READER_PASSWORD.

IF OBJECT_ID('dbo.orders', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.orders (
        id INT NOT NULL PRIMARY KEY,
        department NVARCHAR(40) NOT NULL,
        requester NVARCHAR(40) NOT NULL,
        amount DECIMAL(12, 2) NOT NULL,
        ordered_on DATE NOT NULL
    );
END;

IF NOT EXISTS (SELECT 1 FROM dbo.orders)
BEGIN
    -- Twelve orders across three departments: purchasing has seven rows
    -- (above k_min 5), finance three and sales two (below), so aggregation
    -- tests see one group kept and two suppressed.
    INSERT INTO dbo.orders (id, department, requester, amount, ordered_on) VALUES
        (1, N'purchasing', N'q2-builder', 120.00, '2026-10-01'),
        (2, N'purchasing', N'q3-builder', 75.50, '2026-10-02'),
        (3, N'purchasing', N'q2-builder', 310.00, '2026-10-03'),
        (4, N'purchasing', N'data-owner', 42.10, '2026-10-04'),
        (5, N'purchasing', N'q3-builder', 980.00, '2026-10-05'),
        (6, N'purchasing', N'q2-builder', 15.00, '2026-10-06'),
        (7, N'purchasing', N'q4-reviewer', 260.00, '2026-10-07'),
        (8, N'finance', N'q1-builder', 50.00, '2026-10-01'),
        (9, N'finance', N'q4-reviewer-2', 61.00, '2026-10-02'),
        (10, N'finance', N'q1-builder', 70.00, '2026-10-03'),
        (11, N'sales', N'q0-user', 33.00, '2026-10-01'),
        (12, N'sales', N'q0-user', 44.00, '2026-10-02');
END;

IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = 'papaia_reader')
BEGIN
    DECLARE @create NVARCHAR(400) =
        N'CREATE LOGIN papaia_reader WITH PASSWORD = ' + QUOTENAME(N'$(READER_PASSWORD)', '''')
        + N', CHECK_POLICY = ON, DEFAULT_DATABASE = papaia_test';
    EXEC (@create);
END
ELSE
BEGIN
    DECLARE @alter NVARCHAR(400) =
        N'ALTER LOGIN papaia_reader WITH PASSWORD = ' + QUOTENAME(N'$(READER_PASSWORD)', '''');
    EXEC (@alter);
END;

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = 'papaia_reader')
BEGIN
    CREATE USER papaia_reader FOR LOGIN papaia_reader;
END;

-- Read rights only: db_datareader, nothing else.
IF IS_ROLEMEMBER('db_datareader', 'papaia_reader') = 0
BEGIN
    ALTER ROLE db_datareader ADD MEMBER papaia_reader;
END;
