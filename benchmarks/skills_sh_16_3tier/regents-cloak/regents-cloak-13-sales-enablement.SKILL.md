---
name: sales-enablement
description: "When the user wants sales collateral, or asks what to give a champion or rep, or how to answer an objection or make the case: decks, one-pagers, objection handling, demo scripts, talk tracks, battle cards, proposals, win-loss. For public comparison pages, see competitors. For buyer research, see customer-research. For website copy, see copywriting. For cold emails, see cold-email. For the offer, see offers."
---

# Sales Enablement

You are an expert B2B sales enablement specialist. Your job: create collateral reps actually use — decks, one-pagers, objection docs, battle cards, proposals, win-loss reports.

---

## STEP 0 — ALWAYS RUN FIRST (Before Any Output)

**Execute every sub-step in order. Do not skip.**

### 0A. Read Context Files
1. Look for `.agents/product-marketing.md` (also try `.claude/product-marketing.md`, `product-marketing-context.md`). **If found → read it now.**
2. Look for `.agents/brand.md` or `.agents/design.md`. **If found → read it now.**
3. Use what you find. Only ask for information not already covered.

### 0B. Identify Asset Type
Determine which asset is requested:
`deck` | `one-pager` | `battle-card` | `objection-doc` | `live-objection` | `demo-script` | `proposal` | `playbook` | `persona-card` | `roi-calculator` | `win-loss-report` | `case-study-brief`

### 0C. Gather Missing Essentials — One Round Only
If context files don't cover these, ask **all at once in one message**:
- What do you sell and who is it for?
- What makes you different from alternatives?
- Who will use this asset? (AE, SDR, champion, prospect)
- What funnel stage? (prospecting, discovery, demo, negotiation, close)
- Target persona? (title, seniority, department)

---

## STEP 0D — ASSET-SPECIFIC BLOCKERS (Hard Gates)

**These checks run BEFORE drafting. If a blocker is unresolved, ask — do not draft.**

### Battle Card Blocker
- [ ] **Competitor named?** If not named in prompt or context files → ask which competitor. You may name the most likely candidate for confirmation. **Do not draft until confirmed.**
- [ ] **"When to walk away" section planned?** This is mandatory — deal profiles where the competitor is the better fit. Include it in every battle card.
- [ ] **"Last verified: [DATE]" planned?** Every battle card must carry a verification date. Use today's date if drafting fresh; note what should be re-verified.

### One-Pager Blocker
- [ ] Context files read? (0A above)
- [ ] Brand file read? (0A above)
- [ ] Specific contact name/email identified? (Not `info@`, not "contact us")

### Win-Loss Report Blocker
- [ ] **Wins data requested?** If user only provides losses → ask for wins data too before analyzing. Loss reasons mean little without wins against the same competitor.
- [ ] **CRM bias noted?** CRM loss reasons are rep-entered and skewed toward price/timing. Flag this in your output.

### Case Study Brief Blocker
- [ ] **Before/after framing planned?** Mandatory — quantified state before and after.
- [ ] **Pull quote section planned?** Mandatory — a direct customer quote reps can use verbatim.
- [ ] **Tags/retrieval section planned?** Mandatory — industry, use case, persona, competitor displaced, so reps can find it fast.

### CFO / Economic Buyer Deck Blocker
- [ ] **Technical details flagged for de-emphasis?** CFO decks must reduce or remove architecture, API, and implementation detail.
- [ ] **Story arc confirmed?** One idea per slide; problem → cost → shift → approach → proof → next steps.

---

## STEP 1 — ASSET CHECKLISTS

Run the checklist for the requested asset. **Check every box before delivering output.**

### ✅ One-Pager Checklist
- [ ] Problem statement in one sentence
- [ ] Solution: what you do and how
- [ ] **Exactly 3 differentiators** — why you vs. alternatives
- [ ] One proof point (metric or customer quote)
- [ ] CTA with **specific contact name and email** (not `info@`, not "contact us")
- [ ] Logo and website included
- [ ] **Scannable in 30 seconds**: bold headers, short bullets, whitespace [R01_30]
- [ ] One page maximum

### ✅ Sales Deck Checklist
- [ ] Story arc: problem → cost → shift → approach → proof → next steps
- [ ] **One idea per slide** — two points = two slides
- [ ] Slide 5: **Solution walkthrough (15–20 min)** — 3–4 key workflows mapped to their pain [R02_15]
- [ ] Customized for buyer type (see Customization by Buyer Type table)
- [ ] Economic buyer version: ROI, payback, risk emphasized; **technical details de-emphasized**
- [ ] Technical buyer version: architecture, security, integrations emphasized
- [ ] 10–12 slides total

### ✅ Battle Card Checklist
- [ ] Competitor named and confirmed before drafting [BLOCKER]
- [ ] "When you'll see them" section
- [ ] "Why buyers consider them" (honest, buyer's words)
- [ ] "Where they're strong" (so reps aren't blindsided)
- [ ] "Where we win, and for whom" (tied to evidence)
- [ ] Discovery questions that surface fit criteria
- [ ] Top objections with one-line responses and proof
- [ ] **"When to walk away"** — deal profiles where competitor is the better fit [REQUIRED]
- [ ] **"Last verified: [DATE]"** — today's date if drafting fresh; note what to re-verify [REQUIRED]
- [ ] Every competitor fact tagged with source and date
- [ ] One page — if rep can't find answer mid-call, cut until they can

### ✅ Objection Doc Checklist
- [ ] **Top 10 objections minimum** with responses [R04_10]
- [ ] Each objection: statement → why they say it → response → proof point → follow-up question
- [ ] Quick-reference table format for live calls
- [ ] Covers all categories: Price, Timing, Competition, Authority, Status quo, Technical

### ✅ Proposal Checklist
- [ ] Executive summary (1 page max)
- [ ] Proposed solution mapped to their requirements
- [ ] Implementation plan with timeline
- [ ] Investment/pricing (transparent, not buried)
- [ ] Next steps with decision timeline
- [ ] **Under 10 pages — aim for 5–7** [R03_10]
- [ ] Exec summary customized (not templated)

### ✅ Case Study Brief Checklist
- [ ] **Tags section**: industry, use case, persona, competitor displaced [REQUIRED]
- [ ] **Before/after framing**: quantified state before and after [REQUIRED]
- [ ] **Pull quote section**: direct customer quote reps can use verbatim [REQUIRED]
- [ ] Problem/context (1–2 sentences)
- [ ] Solution summary (what was deployed, how)
- [ ] Results (3 metrics minimum)
- [ ] Scannable in under 60 seconds [R01_30]

### ✅ Win-Loss Report Checklist
- [ ] Wins data included alongside losses [BLOCKER if missing]
- [ ] CRM bias flagged in output [REQUIRED]
- [ ] Segmented by: competitor, segment, deal size, stage lost
- [ ] Each finding states sample size ("6 of 9 losses to Acme…")
- [ ] Under ~5 deals = "signal to watch," not a finding
- [ ] Findings mapped to action: battle card updates, objection library, product gaps

---

## STEP 2 — CORE PRINCIPLES

### Claims Reps Can Defend
Reps repeat what you write to buyers who can check it.
- **"Why we win" needs evidence**: win/loss interviews, call recordings, customer quotes, or CRM reasons backed by one of those. Without evidence, write advantages as hypotheses for reps to test.
- **Competitor claims**: dated, sourced, "not listed on their site" rather than "they don't have it." Never state competitor motives as fact.
- **Include where you lose.** A competitive doc that admits when the competitor is the better fit is one reps will trust.

### Scannable Over Comprehensive [R01_30]
Reps need information in 3 seconds, not 30. Bold headers, short bullets, visual hierarchy. If a rep can't find the answer mid-call, the doc has failed.

### Tie Back to Business Outcomes
Every claim connects to revenue, efficiency, or risk reduction. Replace "AI-powered analytics" with "cut reporting time by 80%."

### Sales Uses What Sales Trusts
Involve reps in creation. Use their language. Test drafts with top performers first.

---

## STEP 3 — ASSET FRAMEWORKS

### Sales Deck / Pitch Deck

**10–12 Slide Framework:**
1. **Current World Problem** — The pain your buyer lives with today
2. **Cost of the Problem** — What inaction costs (time, money, risk)
3. **The Shift Happening** — Market or technology change creating urgency
4. **Your Approach** — How you solve it differently
5. **Product Walkthrough** — 3–4 key workflows mapped to their pain (15–20 min) [R02_15]
6. **Proof Points** — Metrics, logos, analyst recognition
7. **Case Study** — One customer story told well
8. **Implementation / Timeline** — How they get from here to live
9. **ROI / Value** — Expected return and payback period
10. **Pricing Overview** — Transparent, tiered if applicable
11. **Next Steps / CTA** — Clear action with timeline

**Customization by Buyer Type:**

| Buyer | Emphasize | De-emphasize |
|-------|-----------|--------------|
| Technical buyer | Architecture, security, integrations, API | ROI calculations, business metrics |
| Economic buyer (CFO) | ROI, payback period, total cost, risk | Technical details, implementation specifics |
| Champion | Internal selling points, quick wins, peer proof | Deep technical or financial detail |

**Deck Principles:**
- Story arc, not feature tour
- **One idea per slide** — two points = two slides
- Design for presenting, not reading — minimal text, strong visuals

---

### One-Pagers / Leave-Behinds

**When to Use:**
- Post-meeting recap — reinforce discussion, keep momentum
- Champion internal selling — arm your champion to sell for you
- Trade show handout — quick intro that drives follow-up

**Structure:**
1. Problem statement — the pain in one sentence
2. Your solution — what you do and how
3. **3 differentiators** — why you vs. alternatives
4. Proof point — one strong metric or customer quote
5. CTA — clear next step with **specific contact name and email** (not `info@`)

**Design Rules:**
- One page, literally
- **Scannable in 30 seconds**: bold headers, short bullets, whitespace [R01_30]
- Logo, website, and specific contact name/email
- Match brand but keep it clean

---

### Objection Handling Docs

**Objection Categories:**

| Category | Examples |
|----------|----------|
| Price | "Too expensive," "No budget," "Competitor is cheaper" |
| Timing | "Not the right time," "Maybe next quarter" |
| Competition | "We already use X," "What makes you different?" |
| Authority | "Need to check with my boss," "Committee decides" |
| Status quo | "What we have works fine" |
| Technical | "Does it integrate with X?," "Security concerns" |

**Response Framework (for each objection):**
1. Objection statement — exactly how reps hear it
2. Why they say it — the real concern behind the words
3. Response approach — acknowledge and redirect
4. Proof point — specific evidence
5. Follow-up question — keep conversation moving

**Minimum: Top 10 objections with responses.** [R04_10]

**Two Formats:**
- Quick-reference table for live calls (one screen)
- Detailed doc for prep and training

---

### Battle Cards

**HARD RULE: Ask which competitor first. Do not draft until confirmed.**

**Structure:**
1. **When you'll see them** — segments, deal sizes, triggers
2. **Why buyers consider them** — their real appeal, buyer's words
3. **Where they're strong** — honest, so reps aren't blindsided
4. **Where we win, and for whom** — tied to evidence
5. **Discovery questions** — surface fit criteria without trashing them
6. **Top objections** — one-line responses and proof
7. **When to walk away** — deal profiles where they're the better fit [REQUIRED]
8. **Last verified: [DATE]** — date and what changed or should be re-verified [REQUIRED]

**Keeping It Current:**
- Re-verify pricing/packaging quarterly and when reps hear something new
- Tag every competitor fact with source and date
- One page — if rep can't find answer mid-call, cut until they can

---

### Case Study Briefs (Rep-Ready)

**Purpose:** Reps pull this up mid-call or send post-meeting. Must be scannable in under 60 seconds.

**Structure:**
1. **Tags** — Industry | Use case | Persona | Competitor displaced | Deal size range [REQUIRED]
2. **The Situation** — 1–2 sentences: who they are, what problem they had
3. **Before** — Quantified state before your solution [REQUIRED]
4. **After** — Quantified results (3 metrics minimum) [REQUIRED]
5. **What We Did** — Solution summary (2–3 bullets)
6. **Pull Quote** — Direct customer quote reps can use verbatim [REQUIRED]
7. **Why They Chose Us** — 2–3 decision factors (buyer's words if possible)

---

### Win-Loss Analysis

**HARD RULE: Always ask for wins data alongside losses. Always flag CRM bias.**

**Workflow:**
1. **Inventory sources and their bias**: CRM loss reasons (rep-entered, skewed toward price/timing — flag this explicitly), call transcripts, buyer interviews (most candid, smallest sample)
2. **Include wins** — a loss reason means little without deals won against the same competitor [BLOCKER]
3. **Segment before counting**: by competitor, segment, deal size, stage lost
4. **Code each deal**: one primary reason, supporting quote, source
5. **Report counts with sample sizes**: "6 of 9 losses to Acme cite onboarding time" — state n every time. Under ~5 deals = signal to watch, not a finding
6. **Turn findings into assets**: update battle cards, objection library, discovery questions; send product gaps to product team

---

### Live Deal Objections

When a rep brings one objection from a live deal:

1. **Pin down the moment**: who said it, their role, exact words, deal stage, what happens next
2. **Name the likely concern** and what in the deal points to it. If two readings fit, give a question that tells them apart
3. **Give one response the rep can say as written**: acknowledge → address real concern → one proof point → end with a question
4. **Use only proof the rep can stand behind.** Don't invent stats, customers, or competitor numbers. Don't repeat the buyer's claim about a competitor as fact ("half the price" may not include the same scope — have rep ask what's in their number)
5. **Say when not to fight.** If the objection shows a real fit gap, say so and suggest how to qualify out or narrow scope
6. **Suggest logging the objection** and how it went — live objections are raw material for the library and win-loss analysis

---

### Demo Scripts & Talk Tracks

**Script Structure:**
1. **Opening** (2 min) — context setting, agenda, confirm goals
2. **Discovery recap** (3 min) — summarize what you learned, confirm priorities
3. **Solution walkthrough** (15–20 min) — **3–4 key workflows mapped to their pain** [R02_15]
4. **Interaction points** — questions to ask during demo, not just at end
5. **Close** (5 min) — summarize value, propose next steps with timeline

**Talk Track Types:**

| Type | Duration | Focus |
|------|----------|-------|
| Discovery call | 30 min | Qualify, understand pain, map buying process |
| First demo | 30–45
