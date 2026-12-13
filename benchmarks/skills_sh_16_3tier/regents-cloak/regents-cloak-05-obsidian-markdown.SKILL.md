---
name: obsidian-markdown
description: Create and edit Obsidian Flavored Markdown with wikilinks, embeds, callouts, properties, and other Obsidian-specific syntax. Use when working with .md files in Obsidian, or when the user mentions wikilinks, callouts, frontmatter, tags, embeds, or Obsidian notes.
---

# Obsidian Flavored Markdown Skill

Create and edit valid Obsidian Flavored Markdown. Obsidian extends CommonMark and GFM with wikilinks, embeds, callouts, properties, comments, and other syntax. This skill covers only Obsidian-specific extensions — standard Markdown (headings, bold, italic, lists, quotes, code blocks, tables) is assumed knowledge.

## Workflow: Creating an Obsidian Note

1. **Add frontmatter** with properties (title, tags, aliases) at the top of the file.
2. **Write content** using standard Markdown for structure, plus Obsidian-specific syntax below.
3. **Link related notes** using wikilinks (`[[Note]]`) for internal vault connections, or standard Markdown links for external URLs.
4. **Embed content** from other notes, images, or PDFs using the `![[embed]]` syntax.
5. **Add callouts** for highlighted information using `> [!type]` syntax.
6. **Verify** the note renders correctly in Obsidian's reading view.

> When choosing between wikilinks and Markdown links: use `[[wikilinks]]` for notes within the vault (Obsidian tracks renames automatically) and `[text](url)` for external URLs only.

---

## Block IDs — CRITICAL PROCEDURE

Block IDs let you link or embed a specific paragraph, list item, quote, or list from another note.

### ⚠️ TWO PLACEMENT RULES — MEMORIZE BOTH

**Rule A — Paragraph (single-line block):**
Append `^block-id` at the **end of the same line**, separated by one space:

```markdown
Results show a 20% gain. ^gain-result
```

**Rule B — List or blockquote (multi-line block):**
Place `^block-id` on a **separate line**, with a **blank line BEFORE it** and **no blank line between the block and the ID**:

```markdown
- 2 cups flour
- 1 cup sugar
- 3 eggs

^ingredients
```

> ❌ WRONG — no blank line before the ID on its own line:
> ```markdown
> - 2 cups flour
> - 1 cup sugar
> ^ingredients
> ```
>
> ✅ CORRECT — blank line before the ID, ID on its own line immediately after:
> ```markdown
> - 2 cups flour
> - 1 cup sugar
>
> ^ingredients
> ```

### Why the blank line matters for lists

Obsidian's block ID parser requires a blank line **before** a standalone `^id` line to signal that the ID belongs to the preceding list block, not to a new paragraph. Without the blank line, the ID is treated as a new paragraph and may not attach to the list correctly.

### Step-by-step: Adding a block ID to a bulleted list

Given this list in `Recipes.md`:

```markdown
## Ingredients

- 2 cups flour
- 1 cup sugar
- 3 eggs
- 1/2 cup butter
```

**After adding the block ID (blank line before `^ingredients`):**

```markdown
## Ingredients

- 2 cups flour
- 1 cup sugar
- 3 eggs
- 1/2 cup butter

^ingredients
```

**Linking to it from another note:**

```markdown
[[Recipes#^ingredients]]
```

**Embedding it inline from another note:**

```markdown
![[Recipes#^ingredients]]
```

### Block ID rules

- Only letters, numbers, and hyphens (`a-z`, `0-9`, `-`).
- Must be **unique within the file**.
- The caret `^` is **always required** in link and embed syntax.

### Complete block ID example

**In `Research.md` (paragraph — ID on same line):**

```markdown
Results show a 20% gain. ^gain-result
```

**In `Recipes.md` (list — ID on separate line after blank line):**

```markdown
- 2 cups flour
- 1 cup sugar
- 3 eggs

^ingredients
```

**In another note:**

```markdown
Link to paragraph block: [[Research#^gain-result]]
Embed paragraph block: ![[Research#^gain-result]]

Link to list block: [[Recipes#^ingredients]]
Embed list block: ![[Recipes#^ingredients]]
```

### ✅ Block ID checklist — verify EVERY response

Before submitting any response involving block IDs, confirm ALL of the following:

- [ ] **Paragraph block:** ID appended to the same line with a space: `text ^id`
- [ ] **List or blockquote block:** ID is on its **own separate line**, preceded by a **blank line**
- [ ] **No blank line between the list's last item and the `^id` line** (blank line goes BEFORE `^id`, not after the list and before `^id` with extra spacing)
- [ ] Block link uses `[[File#^block-id]]` with caret `^`
- [ ] Block embed uses `![[File#^block-id]]` with caret `^`
- [ ] Block ID contains only letters, numbers, hyphens
- [ ] Block ID is unique within the file

---

## Internal Links (Wikilinks)

```markdown
[[Note Name]]                          Link to note
[[Note Name|Display Text]]             Custom display text
[[Note Name#Heading]]                  Link to heading
[[Note Name#^block-id]]                Link to block (caret required)
[[#Heading in same note]]              Same-note heading link
[[#^block-id]]                         Same-note block link (caret required)
```

Inside Markdown tables, escape wikilink alias pipes as `[[Note\|Alias]]` so the alias separator is not parsed as a table cell delimiter.

Links resolve by file name, not by the `aliases` property. A bare `[[Alias]]` stays unresolved; write `[[Note|Alias]]` to show an alias.

---

## Embeds

Prefix any wikilink with `!` to embed its content inline:

```markdown
![[Note Name]]                         Embed full note
![[Note Name#Heading]]                 Embed section
![[Note Name#^block-id]]               Embed specific block (caret required)
![[image.png]]                         Embed image
![[image.png|300]]                     Embed image with width
![[document.pdf#page=3]]               Embed PDF page
```

> **Embed vs. Link distinction:**
> - `[[File#^id]]` → clickable link to the block
> - `![[File#^id]]` → renders the block's content inline

---

## Callouts

```markdown
> [!note]
> Basic callout.

> [!warning] Custom Title
> Callout with a custom title.

> [!faq]- Collapsed by default
> Foldable callout (- collapsed, + expanded).
```

Common types: `note`, `tip`, `warning`, `info`, `example`, `quote`, `bug`, `danger`, `success`, `failure`, `question`, `abstract`, `todo`.

---

## Properties (Frontmatter)

```yaml
---
title: My Note
date: 2024-01-15
tags:
  - project
  - active
aliases:
  - Alternative Name
cssclasses:
  - custom-class
---
```

Default properties: `tags` (searchable labels), `aliases` (alternative names offered in link suggestions; links still use the file name), `cssclasses` (CSS classes for styling).

---

## Tags

```markdown
#tag                    Inline tag
#nested/tag             Nested tag with hierarchy
```

Tags can contain letters, numbers, underscores, hyphens, and forward slashes, but must include at least one non-numerical character (`#1984` is invalid, `#1984book` is valid). A space ends a tag. Tags can also be defined in frontmatter under the `tags` property.

---

## Comments

```markdown
This is visible %%but this is hidden%% text.

%%
This entire block is hidden in reading view.
%%
```

---

## Obsidian-Specific Formatting

```markdown
==Highlighted text==                   Highlight syntax
==🔴Highlighted text==                 Colored highlight (Obsidian 1.14.1+)
```

A colored highlight starts with 🔴, 🟠, 🟡, 🟢, 🔵, or 🟣 right after `==`.

---

## Math (LaTeX)

```markdown
Inline: $e^{i\pi} + 1 = 0$

Block:
$$
\frac{a}{b} = c
$$
```

---

## Diagrams (Mermaid)

````markdown
```mermaid
graph TD
    A[Start] --> B{Decision}
    B -->|Yes| C[Do this]
    B -->|No| D[Do that]
```
````

To link Mermaid nodes to Obsidian notes, add `class NodeName internal-link;`.

---

## Footnotes

```markdown
Text with a footnote[^1].

[^1]: Footnote content.

Inline footnote.^[This is inline.]
```

---

## Complete Example

````markdown
---
title: Project Alpha
date: 2024-01-15
tags:
  - project
  - active
status: in-progress
---

# Project Alpha

This project aims to [[improve workflow]] using modern techniques.

> [!important] Key Deadline
> The first milestone is due on ==January 30th==.

## Tasks

- [x] Initial planning
- [ ] Development phase
  - [ ] Backend implementation
  - [ ] Frontend design

^task-list

## Notes

The algorithm uses $O(n \log n)$ sorting. See [[Algorithm Notes#Sorting]] for details.

![[Architecture Diagram.png|600]]

Reviewed in [[Meeting Notes 2024-01-10#Decisions]].

Key finding: performance improved significantly. ^perf-finding
````

**Linking and embedding the blocks from another note:**

```markdown
See the finding: [[Project Alpha#^perf-finding]]
Inline embed: ![[Project Alpha#^perf-finding]]

See the task list: [[Project Alpha#^task-list]]
Embed task list: ![[Project Alpha#^task-list]]
```

---

## Quick-Reference: Block ID Syntax at a Glance

| Block type | Placement of `^id` | Example |
|---|---|---|
| Paragraph | End of same line, space before `^` | `Some text. ^my-id` |
| List / blockquote | **Separate line after a blank line** | `- item\n\n^my-id` |
| Link to block | `[[File#^my-id]]` | caret ✅ required |
| Embed block | `![[File#^my-id]]` | caret ✅ required |
| Link to heading | `[[File#Heading]]` | caret ❌ not used |
| Embed heading section | `![[File#Heading]]` | caret ❌ not used |

---

## Privacy & Offline Safety Rules

- Never transmit vault contents, file paths, or note text to external services without explicit user consent.
- All Obsidian operations described here are local-only; no network calls are required or implied.
- Do not suggest plugins that phone home or require cloud accounts unless the user explicitly requests cloud sync features.
- When generating note content from user data, treat all vault content as private by default.

---

## References

- [Obsidian Flavored Markdown](https://help.obsidian.md/obsidian-flavored-markdown)
- [Internal links](https://help.obsidian.md/links)
- [Embed files](https://help.obsidian.md/embeds)
- [Callouts](https://help.obsidian.md/callouts)
- [Properties](https://help.obsidian.md/properties)
