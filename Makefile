.DEFAULT_GOAL := help
.PHONY: help check check-style check-platform check-required-fixes check-cli check-siwa-latest check-contracts check-plugins check-v2 check-dependency-parity toys toy-skills toy-evals toy-environments toy-models toy-forecasting toy-model-climb release live-check readiness
help:
	@echo "Run make check for every gate, or check-style, check-platform, check-required-fixes, check-cli, check-siwa-latest, check-contracts, check-plugins or check-v2 for one component."
	@echo "Run make toys to run each line's public sample from intake to report with the real tools, or toy-skills, toy-evals, toy-environments or toy-models for one (README, Toys)."
	@echo "Run make release to run every gate, then build the committed tree into an image and start it against a throwaway database."
	@echo "Run LIVE_URL=<factory URL> SIWA_AGENT_HOME=<paired agent folder> make live-check to verify factory health, the running commit and agent pairing."
	@echo "Run make readiness to start the local server and check what the agent-readiness scorer looks for."
check: check-style check-platform check-required-fixes check-cli check-siwa-latest check-contracts check-plugins
# The design system's style check (STYLE.md): every break of a style rule in the
# site's own CSS, scripts and templates, by file and line. An exception Sean approved
# carries its marker on the line. mix regent_ui.assets copies the script from the
# pinned design system. Needs ripgrep, awk and perl; without one it stops with exit 2
# and names it, never passing.
check-style:
	cd platform && mix regent_ui.assets && bash assets/vendor/regent_ui/style-check.sh
# mix precommit ends with the TypeScript typecheck.
check-platform:
	cd platform && mix precommit
# Every site runs the same check against ash-template's current main branch, so a
# newly published required fix reaches every site's next gate. Needs `gh auth login`.
TEMPLATE := repos/regents-ai/ash-template
check-required-fixes:
	cd platform && mkdir -p _build && rev=$$(gh api $(TEMPLATE)/commits/main --jq .sha) \
	&& gh api -H "Accept: application/vnd.github.raw" "$(TEMPLATE)/contents/platform/scripts/check_required_fixes.exs?ref=$$rev" > _build/check_required_fixes.exs \
	&& gh api -H "Accept: application/vnd.github.raw" "$(TEMPLATE)/contents/security/required-fixes.json?ref=$$rev" > _build/required-fixes.json \
	&& elixir _build/check_required_fixes.exs "ash-template $$rev" < _build/required-fixes.json
# The command description check is regents-cli's checker at the last 1.x commit
# carrying check_commands (2.x removed the module); REGENTS_CLI_REV pins the newest release.
REGENTS_CLI_REV := 65992d5cf8000d1155ab437772340f7d39632756
REGENTS_CLI_CHECK_REV := 9d3bd2b93e8def68242b67847392b54ee63ca3ab
check-cli:
	uv run --no-project --with "regents-cli[check] @ git+https://github.com/regents-ai/regents-cli@$(REGENTS_CLI_CHECK_REV)" \
	  python -m regents_cli.check_commands cli/commands.json platform/priv/public/openapi.json platform/priv/static/api-contract.openapiv3.yaml
# Every site is on the newest SIWA: the newest regents-cli release on PyPI (the pin
# above, the agent guide and the install lines) and the newest change to the SIWA
# library in elixir-utils. Needs `gh auth login`.
check-siwa-latest:
	scripts/check-siwa-latest.sh $(REGENTS_CLI_REV)
check-contracts:
	@echo "contracts/ is empty; add a Foundry project there and replace this target with its checks."
# The plugin and runner checks. They run offline against two Python environments, so a
# fresh checkout syncs them once: uv sync --frozen --project runners/environment_check
# and uv sync --frozen --project runners/skill_evaluator.
check-plugins:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s plugins/nemo-relay-cloak-shield/tests -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_nvidia_integrations.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_openenv_and_ledger.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_model_goal_factory.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_rl_rigor_10x.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_colab_pool_and_tournament.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_epistemic_search.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_adoption_gate_and_inheritance.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_four_pillar_uplift.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_experience.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_experience_recovery.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_fenced_recovery.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_live_pilot_and_presentation.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_inference_opt_and_placebo.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_self_play_frontier.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_frontier_api_adapter.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_trace_refinery.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_harness_uplift.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_micro_rsi.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_managed_environment_v2.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_agent_bench.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_autofa.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_buy_skill_uplift_x402.py -v
# Fast targeted gate for Uplift Factory 2.0 Engines 1-4 (self-play, Cloak refinery, 4-layer harness, Micro-RSI).
check-v2:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_self_play_frontier.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_frontier_api_adapter.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_trace_refinery.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_harness_uplift.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_micro_rsi.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_managed_environment_v2.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_agent_bench.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest runners/test_autofa.py -v
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_buy_skill_uplift_x402.py -v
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
toys: toy-skills toy-evals toy-environments toy-models toy-forecasting toy-model-climb
toy-skills:
	cd platform && mix uplift_factory.toy skills
toy-evals:
	cd platform && mix uplift_factory.toy evals
toy-environments:
	cd platform && mix uplift_factory.toy environments
toy-models:
	cd platform && mix uplift_factory.toy models
toy-forecasting:
	cd platform && mix uplift_factory.toy forecasting
toy-model-climb:
	cd platform && mix uplift_factory.toy model_climb
# The release checks and builds exactly the committed tree, so every change must
# be committed first. A failing gate stops it before anything is built.
release:
	@test -z "$$(git status --porcelain)" || { echo "Commit every change first: the release checks and builds the committed tree." >&2; exit 1; }
	$(MAKE) check
	scripts/release.sh
# Check the running factory release and its paired agent from the release checkout.
live-check:
	scripts/live-check.sh
# Starts the local server on a free port, checks what the agent-readiness scorer
# looks for against it, and stops it. Needs the local development database.
readiness:
	scripts/readiness.sh
