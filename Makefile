.DEFAULT_GOAL := help
.PHONY: help check check-style check-platform check-browser check-required-fixes check-cli check-siwa-latest check-contracts check-dependency-parity toys toy-skills toy-evals toy-environments toy-models release live-check readiness
help:
	@echo "Run make check for every gate, or check-style, check-platform, check-browser, check-required-fixes, check-cli, check-siwa-latest or check-contracts for one component."
	@echo "Run make toys to run each line's public sample from intake to report with the real tools, or toy-skills, toy-evals, toy-environments or toy-models for one (README, Toys)."
	@echo "Run make release to run every gate, then build the committed tree into an image and start it against a throwaway database."
	@echo "Run SIWA_AGENT_HOME=<the agent's key folder> SIWA_CLIENT=<its siwa_agent.py> make live-check to check template.regents.sh the way a paired agent does: the CLI, then WebMCP and every public page in headless Chromium."
	@echo "Run make readiness to start the local server and check what the agent-readiness scorer looks for."
check: check-style check-platform check-required-fixes check-cli check-siwa-latest check-contracts
# The design system's style check (STYLE.md): every break of a style rule in the
# site's own CSS, scripts and templates, by file and line. An exception Sean approved
# carries its marker on the line. mix regent_ui.assets copies the script from the
# pinned design system. Needs ripgrep, awk and perl; without one it stops with exit 2
# and names it, never passing.
check-style:
	cd platform && mix regent_ui.assets && bash assets/vendor/regent_ui/style-check.sh
# mix precommit ends with the TypeScript typecheck, the script tests and the
# browser walk.
check-platform:
	cd platform && mix precommit && mix test
# The browser walk alone (platform/test/browser): every page at phone and desktop
# width, and the paths a person takes. It starts its own server on its own database,
# with Privy settings the server makes for itself, so it needs none of the site's.
check-browser:
	cd platform && npm run test:browser
# Every site runs the same check against ash-template's current main branch, so a
# newly published required fix reaches every site's next gate. Needs `gh auth login`.
TEMPLATE := repos/regents-ai/ash-template
check-required-fixes:
	cd platform && mkdir -p _build && rev=$$(gh api $(TEMPLATE)/commits/main --jq .sha) \
	&& gh api -H "Accept: application/vnd.github.raw" "$(TEMPLATE)/contents/platform/scripts/check_required_fixes.exs?ref=$$rev" > _build/check_required_fixes.exs \
	&& gh api -H "Accept: application/vnd.github.raw" "$(TEMPLATE)/contents/security/required-fixes.json?ref=$$rev" > _build/required-fixes.json \
	&& elixir _build/check_required_fixes.exs "ash-template $$rev" < _build/required-fixes.json
# The command description check is regents-cli's own checker at the commit pinned
# here, run by uv straight from GitHub. Move the pin in a commit.
REGENTS_CLI_REV := c12d8563c46e8b5229e32db76c1a104fb469b7b7
check-cli:
	uv run --no-project --with "regents-cli[check] @ git+https://github.com/regents-ai/regents-cli@$(REGENTS_CLI_REV)" \
	  python -m regents_cli.check_commands cli/commands.json platform/priv/public/openapi.json platform/priv/static/api-contract.openapiv3.yaml
# Every site is on the newest SIWA: the newest regents-cli release on PyPI (the pin
# above, the agent guide and the install lines) and the newest change to the SIWA
# library in elixir-utils. Needs `gh auth login`.
check-siwa-latest:
	scripts/check-siwa-latest.sh $(REGENTS_CLI_REV)
check-contracts:
	@echo "contracts/ is empty; add a Foundry project there and replace this target with its checks."
# Read-only comparison with explicitly selected local site checkouts.
# Example: make check-dependency-parity SITES="../regents ../patchbay"
check-dependency-parity:
	@test -n "$(SITES)" || { echo 'Set SITES to the site repository paths to compare.' >&2; exit 2; }
	python3 scripts/check-dependency-parity.py . $(SITES)
# Each line's public sample from its intake to its report, through the operator
# commands, with the real, pinned tools and the sample's documented answers
# (mix uplift_factory.toy). One at a time: the Environments toy's tasks run in
# Docker, and nothing else may start a container meanwhile. What each needs on
# this machine is in the README's Toys section.
toys: toy-skills toy-evals toy-environments toy-models
toy-skills:
	cd platform && mix uplift_factory.toy skills
toy-evals:
	cd platform && mix uplift_factory.toy evals
toy-environments:
	cd platform && mix uplift_factory.toy environments
toy-models:
	cd platform && mix uplift_factory.toy models
# The release checks and builds exactly the committed tree, so every change must
# be committed first. A failing gate stops it before anything is built.
release:
	@test -z "$$(git status --porcelain)" || { echo "Commit every change first: the release checks and builds the committed tree." >&2; exit 1; }
	$(MAKE) check
	scripts/release.sh
# The live site, checked the way an agent checks it (skills/regent-workflow, "Live
# checks"): the CLI as the paired agent whose key is in SIWA_AGENT_HOME, then WebMCP
# and every public page in headless Chromium (scripts/live-check.sh). It writes only
# the agent's own row on the site: when the agent was last seen.
live-check:
	scripts/live-check.sh
# Starts the local server on a free port, checks what the agent-readiness scorer
# looks for against it, and stops it. Needs the local development database.
readiness:
	scripts/readiness.sh
