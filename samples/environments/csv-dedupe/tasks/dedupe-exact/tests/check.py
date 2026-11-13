import csv
import sys

EXPECTED = [['order_id', 'customer', 'total'], ['1001', 'ada@example.com', '12.50'], ['1002', 'grace@example.com', '8.00'], ['1003', 'alan@example.com', '30.25'], ['1004', 'Lovelace, Ada', '5.00']]

try:
    with open("/app/orders.dedup.csv", newline="") as result:
        rows = list(csv.reader(result))
except OSError:
    sys.exit(1)
sys.exit(0 if rows == EXPECTED else 1)
