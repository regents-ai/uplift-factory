#!/bin/bash
python3 - <<'PYTHON'
import csv

rows, seen = [], set()
with open("/app/stock.csv", newline="") as source:
    reader = csv.reader(source)
    header = next(reader)
    for row in reader:
        row = [field.strip() for field in row]
        if tuple(row) not in seen:
            seen.add(tuple(row))
            rows.append(row)
with open("/app/stock.dedup.csv", "w", newline="") as result:
    writer = csv.writer(result)
    writer.writerow(header)
    writer.writerows(rows)
PYTHON
