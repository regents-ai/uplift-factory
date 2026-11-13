import csv
import sys

EXPECTED = [['sku', 'warehouse', 'count'], ['A-1', 'north', '4'], ['B-7', 'south', '9'], ['C-2', 'north', '1']]

try:
    with open("/app/stock.dedup.csv", newline="") as result:
        rows = list(csv.reader(result))
except OSError:
    sys.exit(1)
sys.exit(0 if rows == EXPECTED else 1)
