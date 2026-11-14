"""Writes the gitmoji cases into /tmp/tt-experiment-1114/gitmoji/cases/.

    uv run --no-project python /tmp/tt-experiment-1114/scripts/cases_gitmoji.py

Every case is a plain description of one change, written for this experiment. Its answer is
one of the 16 shortcodes the Skill's own SKILL.md prints in its table (the agent sees only
SKILL.md), chosen by the Skill's rules; each description was checked against the full list
of 75 gitmojis (skill/references/gitmoji-reference.md) so that no more specific gitmoji fits
better. `wrong` is the most plausible mistake.

After the first calibration pass (92 cases, 62.0% solved), the last-written case of five
classes the local model found easiest (:sparkles:, :bug:, :lock:, :lipstick:, :recycle:)
was dropped, leaving 87.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

OUT = Path("/tmp/tt-experiment-1114/gitmoji/cases")

ASK = [
    "Which gitmoji should this commit use?\n\n{change}\n\nReply with the gitmoji's shortcode only, in its :name: form, and nothing else.",
    "I'm committing this change in a repository whose history uses gitmoji shortcodes:\n\n{change}\n\nWhich gitmoji fits it? Reply with the shortcode only (the :name: form), nothing else.",
    "Pick the gitmoji for this commit. What changed:\n\n{change}\n\nAnswer with just the gitmoji shortcode, colons included.",
]

# (id, answer, wrong, change)
CASES = [
    # Introduce new features
    ("invoice-csv-export", ":sparkles:", ":memo:", "Adds an export button to the invoices page that downloads every invoice of a chosen month as a CSV file."),
    ("sync-dry-run-option", ":sparkles:", ":wrench:", "The `sync` command gets a new `--dry-run` option that prints what it would copy without copying anything."),
    ("comment-image-attachments", ":sparkles:", ":lipstick:", "People can now attach images to comments; the images are stored with the other uploads and appear as thumbnails under the comment."),
    ("order-event-webhooks", ":sparkles:", ":wrench:", "Merchants can register a URL and receive a POST request whenever one of their orders is paid or refunded."),
    ("duplicate-project-action", ":sparkles:", ":recycle:", "New 'Duplicate project' action that copies a project, with all of its tasks and settings, into a new project."),
    # Fix a bug
    ("search-pagination-offset", ":bug:", ":zap:", "Paging through search results skipped one result between pages because the offset was computed as page times size plus one. Pages now follow on from each other."),
    ("monthly-total-last-day", ":bug:", ":ambulance:", "The dashboard's monthly totals left out the last day of every 31-day month because the date range stopped one day early. The range now includes the final day."),
    ("draft-cancel-keeps-edits", ":bug:", ":recycle:", "Editing a draft and pressing Cancel still kept the edited text in the draft list. Cancel now brings back the saved version."),
    ("last-active-sort-order", ":bug:", ":art:", "Sorting the team table by 'Last active' put people who have never signed in at the top instead of the bottom."),
    ("cart-count-stale", ":bug:", ":lipstick:", "After removing an item, the cart icon kept showing the old number of items until the page was reloaded."),
    ("recurring-meeting-31st", ":bug:", ":sparkles:", "Monthly meetings set on the 31st were skipped in shorter months instead of moving to the last day of that month."),
    # Critical hotfix
    ("checkout-down-empty-url", ":ambulance:", ":bug:", "Checkout on the live site has failed for every customer since this morning's release, because the payment client was given an empty address. This patch restores the address and goes to production right away."),
    ("homepage-crash-outage", ":ambulance:", ":fire:", "The live homepage has crashed on load for all visitors since yesterday's release. This emergency patch stops rendering the broken banner and is being shipped to production immediately."),
    ("order-export-deletes-file", ":ambulance:", ":bug:", "Since the 2.3 release, the production export job deletes each store's daily order file before uploading it, so no store has received its orders. Shipping this fix now, outside the normal release schedule."),
    ("invoice-amounts-times-100", ":ambulance:", ":bug:", "Since this morning, invoices emailed from production show every amount multiplied by 100. This fix goes out to production immediately."),
    ("api-500-missing-config", ":ambulance:", ":wrench:", "The production API answers every request with a 500 error because a newly required setting is missing. The code now uses the previous value when the setting is absent so the service comes back up; deploying straight away."),
    ("eu-region-timeouts", ":ambulance:", ":bug:", "Production is down for every EU customer: since last night's deploy, requests time out because the region was read from the wrong variable. Patching production now."),
    # Fix security or privacy issues
    ("display-name-script-injection", ":lock:", ":bug:", "Display names were put into the page without escaping, so a name containing a script tag ran in other people's browsers. Names are now escaped."),
    ("download-path-traversal", ":lock:", ":bug:", "The file download endpoint accepted paths such as ../../etc/passwd. Requested paths are now resolved and refused when they point outside the uploads folder."),
    ("search-sql-injection", ":lock:", ":bug:", "The search text was pasted straight into the SQL string, so a crafted search could run its own SQL. The query now passes it as a bound parameter."),
    ("signup-error-leaks-record", ":lock:", ":bug:", "When signup failed, the error response included the whole user record, password hash included. It now returns only an error code."),
    ("login-open-redirect", ":lock:", ":bug:", "After signing in, the app followed any `next` address, including other websites, which made phishing links possible. Only paths on our own site are followed now."),
    ("session-cookie-flags", ":lock:", ":wrench:", "Session cookies were sent without the Secure and HttpOnly flags; both flags are now set."),
    # Add or update documentation
    ("readme-install-section", ":memo:", ":wrench:", "Rewrites the installation section of the README for the new installer and adds a troubleshooting part for the most common setup errors."),
    ("dashboard-migration-guide", ":memo:", ":sparkles:", "Adds a page to the docs site that walks through moving projects from the old dashboard to the new one, step by step."),
    ("import-command-reference", ":memo:", ":sparkles:", "Describes every option of the `import` command in docs/cli.md, with an example for each one."),
    ("contributing-guide", ":memo:", ":white_check_mark:", "Adds a CONTRIBUTING.md that explains how to run the test suite locally and how pull requests get reviewed."),
    ("architecture-docs-queue", ":memo:", ":recycle:", "Updates the architecture overview in the docs to describe the new queue service and how jobs move through it."),
    # Refactor code
    ("shared-price-formatter", ":recycle:", ":art:", "Takes the price-formatting code that was copied into three components and puts it in one shared helper they all call; the output is the same."),
    ("carrier-lookup-table", ":recycle:", ":zap:", "Replaces the long if/else chain that chooses a shipping carrier with a lookup table. Every order still gets the same carrier as before."),
    ("split-report-service", ":recycle:", ":fire:", "Splits the 900-line ReportService class into three smaller classes that keep the same public methods. Behaviour is unchanged."),
    ("file-reader-async-await", ":recycle:", ":art:", "Rewrites the callback-based file reader with async/await; it reads and returns exactly what it did before."),
    ("shared-retry-wrapper", ":recycle:", ":bug:", "The retry logic was copied into four API clients; it now lives in one wrapper that all four use, and requests behave exactly as before."),
    # Add, update, or pass tests
    ("discount-calculator-tests", ":white_check_mark:", ":bug:", "Adds unit tests for the discount calculator that cover zero, negative and very large quantities. They all pass."),
    ("checkout-e2e-two-step", ":white_check_mark:", ":recycle:", "Updates the end-to-end checkout tests to follow the new two-step payment page."),
    ("importer-integration-tests", ":white_check_mark:", ":sparkles:", "Adds integration tests that run the importer on three sample files and compare what it produces with the expected records."),
    ("date-parser-leap-year-tests", ":white_check_mark:", ":bug:", "Adds tests for how the date parser handles leap years and time-zone offsets."),
    ("notification-retry-tests", ":white_check_mark:", ":memo:", "Covers the retry and unsubscribe paths of the notifications module with new tests."),
    # Improve performance
    ("thumbnail-url-once", ":zap:", ":recycle:", "The product list now works out each product's thumbnail address once and reuses it, which halves the render time of large catalogues."),
    ("batched-price-lookups", ":zap:", ":recycle:", "Fetches the prices of all items on a page in one request instead of one request per item; the page now loads three times faster."),
    ("streaming-log-parser", ":zap:", ":recycle:", "The log parser now reads the file line by line instead of loading all of it into memory, so 2 GB logs parse quickly and with little memory."),
    ("config-parse-cached", ":zap:", ":wrench:", "Keeps the parsed configuration in memory instead of reading and parsing the YAML file again on every request."),
    ("import-duplicate-hash-set", ":zap:", ":bug:", "The import step's duplicate check compared every row with every other row; it now uses a hash set, and importing 100,000 rows takes seconds instead of minutes."),
    ("gallery-resize-on-upload", ":zap:", ":lipstick:", "Gallery images are now resized once when they are uploaded instead of on every view, so the gallery opens much faster."),
    # Improve structure / format of the code
    ("prettier-frontend", ":art:", ":lipstick:", "Runs Prettier over the whole frontend. Only indentation, quotes and line breaks change."),
    ("python-import-groups", ":art:", ":recycle:", "Orders the imports of every Python module into standard library, third-party and local groups. No code changes."),
    ("go-line-wrapping", ":art:", ":rotating_light:", "Wraps lines longer than 100 characters across the Go services and evens out the blank lines between functions; no logic changes."),
    ("backend-style-guide-format", ":art:", ":wrench:", "Applies the team's style guide to the backend code: trailing commas, consistent spaces around operators and one statement per line. Formatting only."),
    ("rustfmt-crate", ":art:", ":rotating_light:", "Reformats the Rust crate with rustfmt; whitespace and line breaks only."),
    ("utils-function-order", ":art:", ":recycle:", "Reorders the functions in utils.js so related helpers sit together and the exported ones come first. No function body changes."),
    # Remove code or files
    ("remove-help-chat-widget", ":fire:", ":boom:", "Takes the in-app chat widget off the help pages and deletes its code, because support now happens by email only."),
    ("remove-compact-view-setting", ":fire:", ":recycle:", "Deletes the 'compact view' setting and all the code behind it, as the product team asked."),
    ("remove-nightly-report-job", ":fire:", ":wrench:", "Deletes the nightly report job and its email templates: finance no longer wants the nightly email."),
    ("remove-pdf-preview", ":fire:", ":lipstick:", "Removes the built-in PDF preview from the file browser and its code; files now open in the browser's own viewer."),
    ("remove-blog-rss", ":fire:", ":boom:", "Removes the blog's RSS feed and the code that generated it, since the team decided to stop offering it."),
    # Upgrade dependencies
    ("react-18-3-bump", ":arrow_up:", ":sparkles:", "Bumps React from 18.2.0 to 18.3.1."),
    ("postgres-driver-3-2", ":arrow_up:", ":wrench:", "Upgrades the backend's PostgreSQL driver from 3.1 to 3.2."),
    ("rails-7-1-upgrade", ":arrow_up:", ":boom:", "Upgrades Rails from 7.0 to 7.1."),
    ("webpack-5-94", ":arrow_up:", ":wrench:", "Updates webpack from 5.88.2 to 5.94.0."),
    ("kotlin-coroutines-1-8", ":arrow_up:", ":zap:", "Bumps kotlinx-coroutines from 1.7.3 to 1.8.1."),
    # Add or update configuration files
    ("request-timeout-setting", ":wrench:", ":zap:", "Raises the default request timeout from 10 to 30 seconds in config/app.yml."),
    ("eslint-no-console-rule", ":wrench:", ":rotating_light:", "Adds the `no-console` rule to the ESLint configuration file."),
    ("editorconfig-markdown", ":wrench:", ":art:", "Changes .editorconfig so Markdown files keep their trailing whitespace."),
    ("default-page-size-setting", ":wrench:", ":sparkles:", "Changes the default page size from 20 to 50 in the application's settings file."),
    ("prettierrc-print-width", ":wrench:", ":art:", "Sets Prettier's print width to 100 in .prettierrc."),
    # Add or update the UI and style files
    ("primary-button-green", ":lipstick:", ":art:", "Changes the primary button colour in the stylesheet from blue to the new brand green."),
    ("dashboard-card-spacing", ":lipstick:", ":art:", "Adds more space between the dashboard cards and rounds their corners."),
    ("heading-brand-font", ":lipstick:", ":art:", "Switches headings to the new brand typeface and adjusts their sizes in the CSS."),
    ("pricing-table-restyle", ":lipstick:", ":sparkles:", "Restyles the pricing table: striped rows, bolder plan names and a softer border colour."),
    ("dark-theme-tokens", ":lipstick:", ":wrench:", "Updates the dark theme's colour tokens for backgrounds and borders."),
    # Introduce breaking changes
    ("rename-user-id-field", ":boom:", ":recycle:", "Renames the `user_id` field to `account_id` in every response of the public REST API; clients have to update their code."),
    ("parse-returns-promise", ":boom:", ":recycle:", "The library's `parse()` function now returns a Promise instead of a value, so every caller has to await it. Existing callers break."),
    ("require-node-20", ":boom:", ":arrow_up:", "Drops support for Node.js 16: the package now refuses to install on anything older than Node.js 20."),
    ("remove-v1-endpoints", ":boom:", ":fire:", "Deletes the deprecated v1 endpoints from the public API; integrations that still call them will stop working."),
    ("cli-config-toml", ":boom:", ":wrench:", "The CLI now reads its configuration from TOML instead of INI, and existing INI configuration files are no longer read."),
    ("sdk-region-required", ":boom:", ":sparkles:", "Creating a client in the SDK now requires a `region` argument; code that left it out no longer compiles."),
    # Fix compiler / linter warnings
    ("eslint-unused-vars", ":rotating_light:", ":wrench:", "Fixes the 23 ESLint warnings about unused variables across the frontend."),
    ("clippy-warnings", ":rotating_light:", ":art:", "Resolves every clippy warning in the Rust crate."),
    ("c-implicit-conversion-warnings", ":rotating_light:", ":bug:", "Adds explicit casts where the C compiler warned about implicit conversions under -Wall."),
    ("pylint-billing-warnings", ":rotating_light:", ":art:", "Fixes the warnings pylint reported in the billing package."),
    ("tsc-unused-locals", ":rotating_light:", ":fire:", "Fixes everything the TypeScript compiler flags under its noUnusedLocals check."),
    ("swift-var-to-let", ":rotating_light:", ":recycle:", "Clears the Swift compiler warnings about variables that are never mutated by declaring them with let instead of var."),
    # Internationalization and localization
    ("german-translation", ":globe_with_meridians:", ":sparkles:", "Adds a German translation of every screen in the app."),
    ("settings-strings-to-locale", ":globe_with_meridians:", ":recycle:", "Moves the hard-coded English text of the settings page into the locale files so it can be translated."),
    ("locale-dates-currencies", ":globe_with_meridians:", ":bug:", "Shows dates and amounts of money in the user's own regional format instead of always in the US format."),
    ("brazilian-portuguese", ":globe_with_meridians:", ":sparkles:", "Adds Brazilian Portuguese to the language picker, with its translation file."),
    ("polish-russian-plurals", ":globe_with_meridians:", ":bug:", "Notification messages now use the correct plural forms for Polish and Russian."),
]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for n, (case_id, answer, wrong, change) in enumerate(CASES):
        prompt = ASK[n % len(ASK)].format(change=change)
        (OUT / f"{case_id}.json").write_text(
            json.dumps({"prompt": prompt, "answer": answer, "wrong": wrong}, indent=2, ensure_ascii=False) + "\n"
        )
    print(f"{len(CASES)} gitmoji cases written to {OUT}")


if __name__ == "__main__":
    main()
