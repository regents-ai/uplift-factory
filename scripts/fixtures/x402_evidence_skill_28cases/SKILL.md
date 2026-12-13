---
name: incident-severity-router-evidence
description: Classify incoming production incident alerts into exact routing tier and SLA code under precedence, maintenance-window, and data-loss override rules.
---

# Incident Severity Router

Classify the incoming production alert and reply with one routing code.
Choose between `P0-PAGE`, `P1-ONCALL`, `P2-TRIAGE`, `P3-BACKLOG`, or `IGNORE-MAINT`.
Return only the routing code with no extra commentary.
