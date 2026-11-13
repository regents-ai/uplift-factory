---
name: release-slug
description: Turn a release title into its release slug, the short name its files and links use.
version: 0.1.0
license: MIT
---

# Release Slug

Use this Skill when a task asks for the release slug of a title.

## Procedure

1. Lowercase the title.
2. Remove every character that is not a letter, a digit or a space. An apostrophe
   is removed without a space: "Don't" becomes "dont".
3. Join the remaining words with single hyphens.

## Output

Reply with the slug only: no quotes, no explanation.
