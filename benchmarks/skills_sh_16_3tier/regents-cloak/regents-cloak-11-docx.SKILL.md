---
name: docx
description: "Use this skill whenever the user wants to create, read, edit, or manipulate Word documents (.docx files) or Word templates (.dotx files). Triggers include: any mention of 'Word doc', 'word document', '.docx', '.dotx', or requests to produce professional documents with formatting like tables of contents, headings, page numbers, or letterheads. Also use when extracting or reorganizing content from .docx or .dotx files, inserting or replacing images in documents, performing find-and-replace in Word files, working with tracked changes or comments, or converting content into a polished Word document. If the user asks for a 'report', 'memo', 'letter', 'template', or similar deliverable as a Word or .docx file, use this skill. Do NOT use for PDFs, spreadsheets, Google Docs, or general coding tasks unrelated to document generation."
license: Complete terms in LICENSE.txt
---

# DOCX creation, editing, and analysis

A `.docx` is a ZIP archive of XML files. Choose your approach by task:

| Task | Approach |
|---|---|
| **Create** a new document | Write a `docx` (npm) script — see gotchas below |
| **Edit** an existing document | unpack → edit `word/document.xml` → `zip` (docx-js cannot open existing files) |
| **Read** content | `pandoc -t markdown file.docx` |

> Script paths below are relative to this skill's directory.

## Creating with docx-js — mandatory rules (read every one before writing code)

`docx` is preinstalled — do not run `npm install` first; write the script and `require('docx')` directly. Only if that require fails: `npm install docx`.

### [R01] Page size — A4 is the default

**Page size defaults to A4.** If the user asks for US Letter you MUST explicitly set:

```js
page: {
  size: {
    width: 12240,   // 8.5" × 1440 DXA/inch
    height: 15840,  // 11"  × 1440 DXA/inch
  }
}
```

DXA unit: 1440 DXA = 1 inch. Always note in your reply that A4 is the default and that you are overriding it for US Letter.

### [R01b] Landscape orientation — do NOT pre-swap dimensions

**Landscape:** pass the **portrait** dimensions and add `orientation: PageOrientation.LANDSCAPE` — docx-js swaps width/height internally. Never pass pre-swapped values (e.g. width 15840, height 12240 for US Letter landscape is WRONG — pass width 12240, height 15840 plus the orientation flag).

```js
// CORRECT — portrait dims + orientation flag
page: {
  size: { width: 12240, height: 15840 },
  orientation: PageOrientation.LANDSCAPE,
}

// WRONG — do not pre-swap
page: {
  size: { width: 15840, height: 12240 },  // ← never do this
}
```

### [R02] Tables — dual widths required

**Tables need dual widths:** set `columnWidths` on the table AND `width` on every cell, both in `WidthType.DXA`. Never use `WidthType.PERCENTAGE` — it breaks in Google Docs. Column widths must sum to the table width.

```js
new Table({
  width: { size: 9360, type: WidthType.DXA },
  columnWidths: [4680, 4680],   // must sum to 9360
  rows: [
    new TableRow({
      children: [
        new TableCell({
          width: { size: 4680, type: WidthType.DXA },
          children: [new Paragraph("Cell A")],
        }),
        new TableCell({
          width: { size: 4680, type: WidthType.DXA },
          children: [new Paragraph("Cell B")],
        }),
      ],
    }),
  ],
})
```

### [R03] Table shading — CLEAR only, never SOLID

**Table shading:** use `ShadingType.CLEAR` with a `fill` color hex. **Never use `ShadingType.SOLID`** — it renders the cell black.

```js
// CORRECT — light gray header cell
shading: {
  type: ShadingType.CLEAR,
  color: "auto",
  fill: "D3D3D3",   // light gray
}

// WRONG
shading: { type: ShadingType.SOLID, fill: "D3D3D3" }  // ← renders black
```

### [R04] Lists — use numbering config, never literal bullets

**Lists:** never insert `•` literally. Use a `numbering` config with `LevelFormat.BULLET`.

```js
const doc = new Document({
  numbering: {
    config: [{
      reference: "bullet-list",
      levels: [{
        level: 0,
        format: LevelFormat.BULLET,
        text: "\u2022",
        alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 720, hanging: 360 } } },
      }],
    }],
  },
  // ...
});

// In a paragraph:
new Paragraph({
  text: "List item",
  numbering: { reference: "bullet-list", level: 0 },
})
```

### [R05] ImageRun — type field is required

**`ImageRun` requires `type:`** (`"png"`, `"jpg"`, `"gif"`, `"bmp"`, `"svg"`). Omitting it throws at runtime.

```js
new ImageRun({
  data: fs.readFileSync("logo.png"),
  type: "png",          // ← required
  transformation: { width: 100, height: 100 },
})
```

### [R06] PageBreak — must be inside a Paragraph

**`PageBreak` must be inside a `Paragraph`.**

```js
new Paragraph({
  children: [new PageBreak()],
})
```

### [R07] No newlines — use separate Paragraphs

**Never use `\n`** inside text strings. Use separate `Paragraph` elements for each line.

### [R08] Headings — style every level used

**Headings:** style every level you use (`title`, `heading1`, `heading2`…) in `styles.default`. Every level needs its own `font`, `size`, `bold`, `before`, `after`, and `keepNext` — the built-in styles set none of them.

```js
styles: {
  default: {
    heading1: {
      run: { font: "Arial", size: 32, bold: true },
      paragraph: { spacing: { before: 240, after: 120 }, keepNext: true },
    },
    heading2: {
      run: { font: "Arial", size: 28, bold: true },
      paragraph: { spacing: { before: 200, after: 100 }, keepNext: true },
    },
  },
}
```

### [R09] TOC — use HeadingLevel.* or set outlineLevel

**TOC:** headings must use built-in `HeadingLevel.*` constants. Custom heading styles need `outlineLevel` set or they won't appear in the TOC.

```js
new Paragraph({
  text: "Chapter 1",
  heading: HeadingLevel.HEADING_1,   // built-in — appears in TOC automatically
})
```

### [R10] Dot-leaders — use PositionalTab

**Dot-leader / right-aligned-on-same-line:** use `PositionalTab` inside a `TextRun`, not literal `.` characters or space padding.

```js
new Paragraph({
  children: [
    new TextRun("Introduction"),
    new TextRun({
      children: [
        new PositionalTab({
          alignment: PositionalTabAlignment.RIGHT,
          relativeTo: PositionalTabRelativeTo.MARGIN,
          leader: PositionalTabLeader.DOT,
        }),
      ],
    }),
    new TextRun("1"),
  ],
})
```

### [R11] accept_changes.py — known limitation

`accept_changes.py` (LibreOffice) joins deleted paragraphs correctly, **except** when the deleted paragraph is followed by an empty spacer paragraph. Check paragraph deletions in the XML when this matters.

---

## Pre-flight checklist — run through this before finalising any docx-js script

```
[ ] Page size: A4 by default — did user ask for US Letter? → set width:12240, height:15840
[ ] Landscape: using portrait dims + PageOrientation.LANDSCAPE, NOT pre-swapped dims
[ ] Tables: columnWidths on table AND width on every cell, both WidthType.DXA
[ ] Table shading: ShadingType.CLEAR (not SOLID)
[ ] Lists: numbering config with LevelFormat.BULLET (no literal • characters)
[ ] ImageRun: type: field present
[ ] PageBreak: wrapped in Paragraph
[ ] No \n in strings — separate Paragraph elements used
[ ] Heading styles: every used level defined in styles.default with font/size/spacing/keepNext
[ ] TOC headings: HeadingLevel.* or outlineLevel set on custom styles
[ ] Dot-leaders: PositionalTab used (not spaces or dots)
```

---

## Verify the output

After writing a `.docx`, render it and inspect it:

```bash
zip -d output.docx '*/' >/dev/null || true
python scripts/office/soffice.py --headless --convert-to pdf output.docx
pdftoppm -jpeg -r 100 output.pdf page
ls page-*.jpg   # then Read the images
```

`pdftoppm` zero-pads page numbers to the width of the page count (`page-01.jpg`…`page-12.jpg`).

---

## Editing existing documents

Legacy `.doc` files must be converted first: `python scripts/office/soffice.py --headless --convert-to docx file.doc`.

```bash
python3 -c "import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall('unpacked')" doc.docx
python scripts/merge_runs.py unpacked/
# edit unpacked/word/document.xml in place — do NOT reformat or pretty-print
(cd unpacked && rm -f ../out.docx && zip -XrDy ../out.docx .)
python scripts/office/validate.py out.docx --original doc.docx
```

Word splits text across many `<w:r>` runs. `merge_runs.py` merges adjacent identically-formatted runs without changing content or rendering; it also accepts a `.docx` directly (`python scripts/merge_runs.py doc.docx -o merged.docx`).

**Tracked changes:** when redlining, validate with `--author "<the name you redlined under>"` (needs `--original`). Wrap runs in `<w:ins>`/`<w:del>` with `w:id`, `w:author`, `w:date` attributes. Inside `<w:del>`, the text element is `<w:delText>`, not `<w:t>`. A deleted paragraph mark means "merge this paragraph into the next". The `<w:del/>` must come before the rPr's other children; their order is schema-enforced.

To produce a clean copy with all tracked changes accepted: `python scripts/accept_changes.py in.docx out.docx`.

---

## Comments

```bash
# Against an already-unpacked directory
python scripts/comment.py unpacked/ "Fees & expenses cap is too low"
python scripts/comment.py unpacked/ "Agreed" --parent 0

# Against a .docx directly
python scripts/comment.py contract.docx "This cap is too low" -o annotated.docx
```

The script writes `comments.xml`, `commentsExtended.xml`, `commentsIds.xml`, `commentsExtensible.xml`, the relationships, and the content-type overrides. It then prints the `<w:commentRangeStart>`/`<w:commentRangeEnd>`/`<w:commentReference>` snippet to add to `word/document.xml`.

---

## Other gotchas

- **Don't use a table as a horizontal rule** — use a paragraph bottom border instead.
- **`WidthType.PERCENTAGE`** breaks in Google Docs — always use `WidthType.DXA`.

---

## Dependencies

`docx` (npm, preinstalled — install only if `require('docx')` fails) · `pandoc` · LibreOffice (`soffice`) · `pdftoppm` (Poppler)
