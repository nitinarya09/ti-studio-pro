import time
import sqlite3
import csv
import zipfile
import os
import io

db_path = "POL Analyser/payments.db"
conn = sqlite3.connect(db_path)

t0 = time.time()
zip_name = "test_export.zip"
with zipfile.ZipFile(zip_name, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    # Stream flag_2_summary (78,946 rows)
    with zf.open("Flag_02_Summary.csv", "w") as f_out:
        text_wrapper = io.TextIOWrapper(f_out, encoding='utf-8', newline='')
        writer = csv.writer(text_wrapper)
        cur = conn.cursor()
        cur.arraysize = 50000
        cur.execute("SELECT * FROM flag_2_summary")
        writer.writerow([d[0] for d in cur.description])
        while True:
            rows = cur.fetchmany(50000)
            if not rows:
                break
            writer.writerows(rows)
        text_wrapper.flush()

    # Stream flag_2_detail (1,106,163 rows)
    with zf.open("Flag_02_Detail.csv", "w") as f_out:
        text_wrapper = io.TextIOWrapper(f_out, encoding='utf-8', newline='')
        writer = csv.writer(text_wrapper)
        cur = conn.cursor()
        cur.arraysize = 50000
        cur.execute("SELECT * FROM flag_2_detail")
        writer.writerow([d[0] for d in cur.description])
        while True:
            rows = cur.fetchmany(50000)
            if not rows:
                break
            writer.writerows(rows)
        text_wrapper.flush()

t1 = time.time()
sz_mb = os.path.getsize(zip_name) / (1024 * 1024)
print(f"Exported BOTH Flag 2 Summary (78k) AND Detail (1.1M rows) into ZIP in: {t1 - t0:.2f} seconds! ZIP Size: {sz_mb:.1f} MB")
if os.path.exists(zip_name):
    os.remove(zip_name)
