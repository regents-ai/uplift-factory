---
name: csv-dedupe
description: Remove duplicate rows from a CSV file, keeping the first of each and the header.
---

# CSV dedupe

Use this when someone asks to remove duplicate rows from a CSV file.

1. Read the file with Python's `csv` module, never by splitting lines on commas: a
   quoted field can hold a comma or a line break.
2. Keep the header row as it is.
3. Decide what makes two rows the same. By default it is every field. When the person
   names a column (for example `email`), two rows are the same when that column is.
4. Keep the first row of each group, in the order the rows came, and drop the rest.
5. Unless the person says otherwise, compare fields with the spaces around them
   removed, and write them out that way.
6. Write the result to the file the person names, with the same header and the same
   delimiter, and say how many rows were dropped.
