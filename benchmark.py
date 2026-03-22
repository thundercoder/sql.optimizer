import os
import time
from collections import Counter

import pyodbc

# DB Connection Config — set these environment variables before running.
# See .env.example for reference.
DB_CONFIG = {
    "host":     os.environ.get("SQL_HOST", "your-server.database.windows.net"),
    "dbname":   os.environ.get("SQL_DB", "YourDatabase"),
    "user":     os.environ.get("SQL_USER", "your_user"),
    "password": os.environ.get("SQL_PASSWORD", "your_password"),
}

ORIGINAL_SQL_FILE = "original_baseline.sql"  # Keep a copy of your starting point here
TARGET_SQL_FILE = "target_function.sql"  # The file the AI edits


def run_query(cursor, query):
    cursor.execute(query)
    return cursor.fetchall()


def build_connection_string(config):
    return (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={config['host']};"
        f"DATABASE={config['dbname']};"
        f"UID={config['user']};"
        f"PWD={config['password']};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
        "Connection Timeout=30;"
    )


def rows_to_counter(rows):
    # Counter gives SQL EXCEPT ALL-like multiset semantics (including duplicates).
    normalized = [tuple(row) for row in rows]
    return Counter(normalized)


def check_integrity(cursor, original_sql, new_sql):
    original_rows = run_query(cursor, original_sql)
    new_rows = run_query(cursor, new_sql)

    old_counter = rows_to_counter(original_rows)
    new_counter = rows_to_counter(new_rows)
    return old_counter == new_counter


def try_clear_plan_cache(cursor):
    try:
        cursor.execute("DBCC FREEPROCCACHE;")
    except Exception as exc:
        # Not all SQL Server roles can clear plan cache (common on Azure SQL).
        print(f"WARN: Could not clear plan cache ({exc}). Continuing with warm cache.")


def benchmark():
    conn_str = build_connection_string(DB_CONFIG)
    conn = pyodbc.connect(conn_str, autocommit=True)
    cur = conn.cursor()

    with open(ORIGINAL_SQL_FILE, 'r') as f:
        original_sql = f.read().strip(';')
    with open(TARGET_SQL_FILE, 'r') as f:
        new_sql = f.read().strip(';')

    print("--- Starting Validation ---")
    if not check_integrity(cur, original_sql, new_sql):
        print("RESULT: VALIDATION FAILED (Data mismatch or column order changed)")
        return

    print("RESULT: VALIDATION PASSED. Measuring speed...")

    # Run 3 times and take the average for stability
    times = []
    for _ in range(3):
        try_clear_plan_cache(cur)
        start = time.perf_counter()
        cur.execute(new_sql)
        cur.fetchall()
        times.append(time.perf_counter() - start)

    avg_time = (sum(times) / len(times)) * 1000
    print(f"SCORE: {avg_time:.2f}ms")


if __name__ == "__main__":
    benchmark()