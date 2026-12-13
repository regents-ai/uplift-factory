---
name: copywriting
description: "When the user wants to write or rewrite page copy (homepage, landing, pricing, feature), or asks which headline, promise, or message to lead with. Diagnoses the input first (blank brief, real voice, or point edit) and changes only what it calls for. Claims must be supportable; a declined claim names the evidence that would unlock it. No AI tells like 'it's not X, it's Y' or 'no X, no Y, no Z'. For editing, see copy-editing. For emails, see emails."
---

# Copywriting

## Step 1 — Diagnose First (always state this before writing)

| Situation | Input | Your job |
|---|---|---|
| **A. Blank/slop** | One-liner or generic company-speak | Build from brief; no invented stats/customers |
| **B. Real voice** | Draft with angle, opinion, or recognizable voice | Restore it; keep their argument and vocabulary |
| **C. Point edit** | "Fix this headline / tighten this" | Change only what was asked + minimum context |

State diagnosis in one line with evidence before writing.

---

## Step 2 — Claim Rules (non-negotiable)

1. **Write only what the source states.** No invented stats, testimonials, or credentials.
2. **Condition stays in the headline.** "Up to 40% off annual plans" → headline must keep "annual plans." Never move the condition to a footnote. [R02_40]
3. **Implication ≠ fact.** "Syncs every hour" ≠ "always up to date." "SOC 2 Type II" ≠ "bank-grade security." Write what the source states.
4. **No softer version of a declined claim.** Can't cite review count → can't write "trusted by many/thousands." If the line only works because the reader infers the declined claim, it IS the declined claim.
5. **Declined claim must name its unlock.** State: what the claim is, why it fails, closest supportable alternative, and what evidence would unlock it (e.g., "export customer-review data with count and rating").

---

## Step 3 — No AI Tells (hard rules)

**Never write:**
1. **Contrast reveals:** "It's not X, it's Y." "Not just X, but Y." → State Y directly.
2. **Negation lists:** "No setup, no training, no hassle." → Say what DOES happen. One real absence near CTA ("No card required") is fine.
3. **Colon/em-dash reveals in short copy:** "The result? 3x faster." "Cut prep time — no more late nights." → Just say it. **No em dashes in headlines, subheads, ads, or subject lines.** [R03_emdash]
4. **Trailing pile-ons:** End at the claim; don't append comma-clauses.
5. **Stock openers:** "In today's fast-paced world," "Say goodbye to," "Unlock the power of."

**Keep rare:** fragments, lists of three per section, words like "seamless/robust/powerful."

---

## Step 4 — CTA Rules for Built Pages

When delivering HTML or a built component:

- CTA must be a usable link (real URL, `tel:`, `mailto:`) or a working form submit button.
- **Never use `#` or `example.com` as the href.**
- If no URL is supplied: link the CTA to an existing section on the page (e.g., `#contact`).
- **Add a code comment telling the owner which link or `action` to swap** — where the visitor won't read it. Example: `<!-- TODO: replace href="#contact" with your booking URL -->` [R03_action]
- Never disable the CTA or write "coming soon" because a URL is missing.

---

## Step 5 — Specificity Rule

- Vague: "Save time on your workflow"
- **Specific: "Cut your weekly reporting from 4 hours to 15 minutes"** [R01_15]

Use real numbers from the brief. Flag missing proof as `[NEED: ...]` rather than inventing it.

---

## Drafting Protocol

1. Break into named units: headline, subhead, CTA, each section.
2. Draft 2–3 candidates per unit; keep best; fix its worst flaw; lock it.
3. **Three-question gate** per line:
   - Can the reader picture it?
   - Can it be proven true or false?
   - Could a competitor write this exact sentence? (If yes → rewrite or flag `[NEED: differentiator]`)

---

## Output Format

**Point edit (C):** Return only changed lines + one-line reason each.

**Full page copy:**
- **Copy** — organized by section (Headline / Subhead / CTA / sections)
- **Annotations** — one line per key choice
- **Alternatives** — 2–3 headline/CTA options with rationale

**HTML deliverable:** Start at `<!DOCTYPE html>`, end at `</html>`. No code fence or preamble. Owner notes go in HTML comments inside the file.

---

## Quick Self-Check Before Delivering

- [ ] Diagnosis stated?
- [ ] No invented claims or softened declined claims?
- [ ] Conditions kept in headlines (not footnoted)?
- [ ] No em dashes in short copy?
- [ ] No negation lists or contrast reveals?
- [ ] CTA links to real destination or existing section + owner swap comment?
- [ ] Specifics from brief used (not vague substitutes)?
