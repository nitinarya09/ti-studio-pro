import time
import sqlite3
import pandas as pd
import xlsxwriter
import os

db_path = "POL Analyser/payments.db"
conn = sqlite3.connect(db_path)
df = pd.read_sql_query("SELECT * FROM flag_6_detail", conn) # 1,226 rows
print("Flag 6 rows:", len(df))

# Test Flag 1 detail (489k rows) or take 50,000 rows sample
df_sample = pd.read_sql_query("SELECT * FROM flag_2_detail LIMIT 50000", conn)
print("Flag 2 sample 50k rows loaded in memory")

# Benchmark xlsxwriter cell by cell vs write_row
t0 = time.time()
wb = xlsxwriter.Workbook("test_fast.xlsx", {'constant_memory': True})
ws = wb.add_worksheet("Detail")
ws.write_row(0, 0, list(df_sample.columns))
vals = df_sample.fillna("").values
for r_idx, row in enumerate(vals):
    ws.write_row(r_idx + 1, 0, row)
wb.close()
t1 = time.time()
print(f"50,000 rows with ws.write_row took: {t1 - t0:.2f} seconds")
if os.path.exists("test_fast.xlsx"):
    os.remove("test_fast.xlsx")
