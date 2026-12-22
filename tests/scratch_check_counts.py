import sqlite3
import os

db_path = "POL Analyser/payments.db"
if os.path.exists(db_path):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cur.fetchall()]
    print("Tables:", tables)
    for t in tables:
        if any(k in t for k in ["flag_2", "flag_3", "flag_6", "flag_1"]):
            cnt = conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
            print(f"Table {t}: {cnt:,} rows")
else:
    print("No db at", db_path)
