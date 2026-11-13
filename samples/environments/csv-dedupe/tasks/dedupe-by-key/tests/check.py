import csv
import sys

EXPECTED = [['email', 'name', 'signed_up'], ['ada@example.com', 'Ada', '2026-01-04'], ['grace@example.com', 'Grace', '2026-01-05'], ['alan@example.com', 'Alan', '2026-02-12']]

try:
    with open("/app/signups.dedup.csv", newline="") as result:
        rows = list(csv.reader(result))
except OSError:
    sys.exit(1)
sys.exit(0 if rows == EXPECTED else 1)
