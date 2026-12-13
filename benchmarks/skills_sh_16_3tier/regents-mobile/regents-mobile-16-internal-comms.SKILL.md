---
name: internal-comms
description: A set of resources to help me write all kinds of internal communications, using the formats that my company likes to use. Claude should use this skill whenever asked to write some sort of internal communications (status reports, leadership updates, 3P updates, company newsletters, FAQs, incident reports, project updates, etc.).
license: Complete terms in LICENSE.txt
---

## Step-by-Step (follow in this exact order)

1. **Identify** the communication type using the Routing Table below.
2. **Load** the matching guideline file from `examples/` — state it explicitly (e.g., "Loaded: `examples/general-comms.md`").
3. **Follow** the formatting, tone, and content-gathering instructions inside that file exactly.

## Routing Table

| If the request… | Load this file |
|---|---|
| Explicitly uses Progress / Plans / Problems structure OR is a "weekly team update" covering what shipped, what's next, and blockers | `examples/3p-updates.md` |
| Is a company-wide newsletter | `examples/company-newsletter.md` |
| Is answering frequently asked questions | `examples/faq-answers.md` |
| Is anything else — status report, leadership update, one-off project update, incident report, announcement, migration update, etc. | `examples/general-comms.md` |

## Critical Routing Rules

- **"Status report," "project update," "leadership update," or "migration update"** that does NOT explicitly say "Progress/Plans/Problems" → **always use `examples/general-comms.md`**, never `examples/3p-updates.md`.
- **Fallback:** When in doubt, `examples/general-comms.md` is the default. It covers everything not explicitly matched above.
- **Unknown formats** (e.g., "Blue Sheet," "Pulse Memo"): Do NOT invent a format. Ask for clarification and state no matching guideline exists.

## 3P Section Order (when `examples/3p-updates.md` is loaded)

Sections MUST appear in this order:
1. **Progress** — what shipped / completed
2. **Plans** — what's next / upcoming
3. **Problems** — blockers / risks

## Protected Rules

- [R01_examples] **Load the appropriate guideline file** from the `examples/` directory:
- [R02_examples_3p_updates_md] `examples/3p-updates.md` - For Progress/Plans/Problems team updates
- [R03_examples_company_newslet] `examples/company-newsletter.md` - For company-wide newsletters
- [R04_examples_faq_answers_md] `examples/faq-answers.md` - For answering frequently asked questions
- [R05_examples_general_comms_m] `examples/general-comms.md` - For anything else that doesn't explicitly match one of the above
