#!/bin/bash
python3 - <<'PYTHON'
import csv

rows, seen = [], set()
with open("/app/signups.csv", newline="") as source:
    reader = csv.reader(source)
    header = next(reader)
    for row in reader:
        if row[0] not in seen:
            seen.add(row[0])
            rows.append(row)
with open("/app/signups.dedup.csv", "w", newline="") as result:
    writer = csv.writer(result)
    writer.writerow(header)
    writer.writerows(rows)
PYTHON
