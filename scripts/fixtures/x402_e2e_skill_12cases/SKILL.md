---
name: incident-severity-router
description: Classify incoming production incident alerts into routing tier and SLA code.
---

# Incident Severity Router

Classify the alert and reply with the routing code.
Choose between `P0-PAGE`, `P1-ONCALL`, `P2-TRIAGE`, `P3-BACKLOG`, or `IGNORE-MAINT`.
Return only the routing code.
