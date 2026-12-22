import pandas as pd
import sqlite3
from openpyxl import load_workbook

# =====================================
# LOAD EXCEL FILE
# =====================================

file_path = "sample.xlsx"

wb = load_workbook(file_path, data_only=True)
ws = wb.active

# =====================================
# EXTRACT HEADERS
# =====================================

final_headers = []

# =====================================
# ROW 5 HEADERS
# =====================================

for col_num, cell in enumerate(ws[5], start=1):

    if cell.value is None:
        continue

    header_text = str(cell.value).strip()

    # =====================================
    # COLUMN A HANDLING
    # =====================================

    if col_num == 1:

        final_headers.append(header_text)

    # =====================================
    # COLUMN B SPECIAL HANDLING
    # =====================================

    elif col_num == 2:

        # Split ONLY by newline
        split_headers = header_text.split("\n")

        for h in split_headers:

            h = h.strip()

            if h != "":
                final_headers.append(h)

# =====================================
# ROW 6 HEADERS
# =====================================

for cell in ws[6]:

    if cell.value is None:
        continue

    header_text = str(cell.value).strip()

    # Split by "/"
    split_headers = header_text.split("/")

    for h in split_headers:

        h = h.replace("\n", "").strip()

        if h != "":
            final_headers.append(h)

print("\nDetected Headers:\n")
print(final_headers)

# =====================================
# CREATE DATABASE
# =====================================

conn = sqlite3.connect("salary_data.db", timeout=30.0)
cursor = conn.cursor()

# =====================================
# SAFE SQL COLUMN NAMES
# =====================================

safe_headers = []

for h in final_headers:

    safe = (
        h.replace("/", "_")
         .replace(".", "")
         .replace(" ", "_")
         .replace("-", "_")
         .replace("(", "")
         .replace(")", "")
    )

    safe_headers.append(safe)

# =====================================
# DROP OLD TABLE
# =====================================

cursor.execute("DROP TABLE IF EXISTS salary_data")

# =====================================
# CREATE TABLE
# =====================================

columns_sql = ""

for col in safe_headers:
    columns_sql += f'"{col}" TEXT,'

columns_sql = columns_sql.rstrip(",")

create_query = f"""
CREATE TABLE salary_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    {columns_sql}
)
"""

cursor.execute(create_query)

# =====================================
# DATA START ROW
# =====================================

data_start_row = 8

# =====================================
# READ DATA ROWS
# =====================================

for row in ws.iter_rows(min_row=data_start_row, values_only=True):

    # =====================================
    # SKIP INVALID ROWS
    # =====================================

    row_text = " ".join(
        [str(cell).strip() for cell in row if cell is not None]
    )

    # Skip repeated headers
    if (
        "Sr No" in row_text
        or "Employee Name" in row_text
        or "Basic Pay" in row_text
        or "D.A." in row_text
        or "Grade Pay" in row_text
    ):
        continue

    # Skip Total rows
    if "Total" in row_text:
        continue

    # Skip Pay Scale rows
    if "PAY SCALE" in row_text:
        continue

    extracted_values = []

    # =====================================
    # PROCESS EACH COLUMN
    # =====================================

    for col_num, cell in enumerate(row, start=1):

        if cell is None:
            continue

        cell_text = str(cell).strip()

        # =====================================
        # COLUMN A HANDLING
        # =====================================

        if col_num == 1:

            extracted_values.append(cell_text)

        # =====================================
        # COLUMN B SPECIAL HANDLING
        # =====================================

        elif col_num == 2:

            split_values = cell_text.split("\n")

            for value in split_values:

                value = value.strip()

                if value != "":
                    extracted_values.append(value)

        # =====================================
        # OTHER COLUMNS
        # =====================================

        else:

            split_values = cell_text.split("\n")

            for value in split_values:

                value = value.strip()

                if value != "":
                    extracted_values.append(value)

    # =====================================
    # MATCH TOTAL COLUMNS
    # =====================================

    while len(extracted_values) < len(safe_headers):
        extracted_values.append("")

    extracted_values = extracted_values[:len(safe_headers)]

    # =====================================
    # INSERT INTO DATABASE
    # =====================================

    placeholders = ",".join(["?"] * len(safe_headers))

    insert_query = f"""
    INSERT INTO salary_data (
        {",".join([f'"{c}"' for c in safe_headers])}
    )
    VALUES ({placeholders})
    """

    cursor.execute(insert_query, extracted_values)

# =====================================
# SAVE DATABASE
# =====================================

conn.commit()

print("\nDatabase Created Successfully")

# =====================================
# EXPORT DATABASE TO EXCEL
# =====================================

df = pd.read_sql("SELECT * FROM salary_data", conn)

# Remove ID column
if "id" in df.columns:
    df.drop(columns=["id"], inplace=True)

# =====================================
# EXPORT FILE
# =====================================

output_file = "structured_output.xlsx"

df.to_excel(output_file, index=False)

print(f"\nStructured Excel Created : {output_file}")

# =====================================
# CLOSE DATABASE
# =====================================

conn.close()