There is a CSV file at /app/stock.csv. Some rows repeat another row except for spaces
around their fields.

Write /app/stock.dedup.csv: the same header, then each distinct row once, compared and
written with the spaces around every field removed, the first time it appears, in the
original order.
