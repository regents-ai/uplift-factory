"""Writes the Dependabot cases into /tmp/tt-experiment-1114/dependabot/cases/.

    uv run --no-project python /tmp/tt-experiment-1114/scripts/cases_dependabot.py

Each case is a made-up repository's file listing, built from parts written for this
experiment. Its answer is computed, not typed: every manifest in the listing is mapped to
its `package-ecosystem` value by the Skill's own table ("Step 1: Detect All Ecosystems")
and its two notes (pnpm and yarn use `npm`; `uv` when `uv.lock` is present, otherwise
`pip`), and the distinct values are sorted and joined with commas. Three places where the
table itself is ambiguous are left out of every case: `*.tf` files (listed for both
`terraform` and `opentofu`), `bun.lockb` (a Bun project's `package.json` would also match
`npm`), and repositories mixing uv and pip projects. `wrong` is the most plausible mistake:
a tool's own name where the table gives another value, or a missed ecosystem.

A first set of 86 larger repositories (one to seven ecosystems) was solved 4.7% of the time
by the local model, so the set was rebuilt from smaller repositories (one to four).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

OUT = Path("/tmp/tt-experiment-1114/dependabot/cases")

# token -> (ecosystem value by the Skill's table, manifest files, code files beside them)
PARTS = {
    "npm": ("npm", ["package.json", "package-lock.json"], ["src/index.js"]),
    "pnpm": ("npm", ["package.json", "pnpm-lock.yaml"], ["src/main.ts"]),
    "yarn": ("npm", ["package.json", "yarn.lock"], ["src/app.tsx"]),
    "pkgjson": ("npm", ["package.json"], ["src/index.ts"]),
    "req": ("pip", ["requirements.txt"], ["main.py"]),
    "reqdev": ("pip", ["requirements.txt", "requirements-dev.txt"], ["app/__init__.py"]),
    "pipenv": ("pip", ["Pipfile", "Pipfile.lock"], ["app.py"]),
    "poetry": ("pip", ["pyproject.toml", "poetry.lock"], ["src/core/__init__.py"]),
    "setuppy": ("pip", ["setup.py", "setup.cfg"], ["lib/__init__.py"]),
    "uv": ("uv", ["pyproject.toml", "uv.lock"], ["src/service/__init__.py"]),
    "docker": ("docker", ["Dockerfile"], []),
    "compose": ("docker-compose", ["docker-compose.yml"], []),
    "go": ("gomod", ["go.mod", "go.sum"], ["main.go"]),
    "gem": ("bundler", ["Gemfile", "Gemfile.lock"], []),
    "cargo": ("cargo", ["Cargo.toml", "Cargo.lock"], ["src/lib.rs"]),
    "composer": ("composer", ["composer.json", "composer.lock"], ["src/Kernel.php"]),
    "pkgcfg": ("nuget", ["packages.config"], []),
    "globaljson": ("dotnet-sdk", ["global.json"], []),
    "maven": ("maven", ["pom.xml"], ["src/main/java/com/example/App.java"]),
    "gradle": ("gradle", ["build.gradle", "settings.gradle"], ["src/main/kotlin/Main.kt"]),
    "mix": ("mix", ["mix.exs", "mix.lock"], ["lib/app.ex"]),
    "swift": ("swift", ["Package.swift", "Package.resolved"], ["Sources/App/main.swift"]),
    "pub": ("pub", ["pubspec.yaml", "pubspec.lock"], ["lib/main.dart"]),
}
WRONG = {
    "npm": "yarn",
    "pip": "poetry",
    "gomod": "go",
    "bundler": "ruby",
    "mix": "hex",
    "devcontainers": "devcontainer",
    "gitsubmodule": "git-submodules",
    "dotnet-sdk": "dotnet",
    "pub": "dart",
    "pre-commit": "precommit",
    "uv": "pip",
    "nuget": "dotnet",
    "docker-compose": "compose",
    "github-actions": "actions",
    "helm": "kubernetes",
    "cargo": "rust",
    "composer": "php",
    "swift": "spm",
    "maven": "java",
    "gradle": "kotlin",
    "docker": "dockerfile",
}
PICKY = ["pub", "gomod", "bundler", "mix", "gitsubmodule", "devcontainers", "dotnet-sdk", "pre-commit", "pip", "uv", "npm", "nuget"]
EXTRAS = [
    "README.md", "LICENSE", ".gitignore", "Makefile", "CHANGELOG.md", ".editorconfig", ".github/CODEOWNERS",
    ".github/pull_request_template.md", ".github/ISSUE_TEMPLATE/bug_report.yml", ".github/dependabot.yml",
    "docs/index.md", ".env.example", "scripts/release.sh", "Taskfile.yml", ".tool-versions", "CONTRIBUTING.md",
]

# id, parts ("token" or "token:dir"; "wf:name"; "csproj:dir/Name"; "helm:dir"; "devc"; "submod"; "precommit"), extra files
SPECS = [
    # one ecosystem
    ("docs-site", "yarn", "docs/getting-started.md docusaurus.config.js"),
    ("express-api", "npm", "src/server.js test/server.test.js .eslintrc.json"),
    ("svelte-pnpm-app", "pnpm", "svelte.config.js src/routes/+page.svelte vite.config.ts"),
    ("vue-yarn-workspace", "yarn pkgjson:packages/ui pkgjson:packages/utils", "packages/ui/src/Button.vue"),
    ("cli-requirements", "req", "tests/test_main.py"),
    ("scraper-pipenv", "pipenv", "scraper/spider.py scraper/items.py"),
    ("poetry-library", "poetry", "tests/test_models.py docs/conf.py docs/index.rst"),
    ("setup-py-package", "setuppy", "MANIFEST.in tests/test_lib.py"),
    ("uv-web-app", "uv", "src/service/routes.py tests/test_routes.py"),
    ("go-cli-tool", "go", ".goreleaser.yaml cmd/root.go"),
    ("go-two-modules", "go go:tools", "tools/tools.go internal/config/config.go"),
    ("go-lambda", "go:functions/thumbnail", "template.yaml functions/thumbnail/handler.go"),
    ("rails-monolith", "gem", "config/routes.rb Procfile app/models/user.rb"),
    ("jekyll-site", "gem", "_config.yml _posts/2026-01-01-hello.md _layouts/default.html"),
    ("rust-crate", "cargo", "LICENSE-MIT LICENSE-APACHE benches/parse.rs"),
    ("rust-workspace", "cargo cargo:crates/parser cargo:crates/cli", "crates/parser/src/lexer.rs"),
    ("php-package", "composer", "phpunit.xml tests/ClientTest.php"),
    ("wordpress-plugin", "composer", "plugin.php includes/settings.php readme.txt"),
    ("legacy-aspnet", "pkgcfg:Web csproj:Web/Web", "Web/Web.config Web.sln"),
    ("dotnet-console-tool", "csproj:src/Tool/Tool", "Tool.sln src/Tool/Commands.cs"),
    ("java-library-maven", "maven", "src/test/java/com/example/AppTest.java"),
    ("android-app-gradle", "gradle gradle:app", "gradle.properties app/src/main/AndroidManifest.xml"),
    ("elixir-library", "mix", "test/app_test.exs .formatter.exs"),
    ("phoenix-json-api", "mix", "lib/api_web/router.ex config/runtime.exs"),
    ("swift-cli", "swift", "Tests/CLITests/CLITests.swift"),
    ("flutter-app", "pub", "test/widget_test.dart analysis_options.yaml"),
    ("dart-package", "pub", "example/main.dart lib/src/parser.dart"),
    ("static-site-image", "docker", "nginx.conf public/index.html public/styles.css"),
    ("single-helm-chart", "helm", "README.md .helmignore"),
    ("workflows-only", "wf:ci wf:release", "bin/backup.sh bin/restore.sh"),
    ("dotfiles-submodules", "submod", "install.sh vim/vimrc zsh/zshrc"),
    ("handbook-precommit", "precommit", "handbook/onboarding.md handbook/holidays.md"),
    ("devcontainer-template", "devc", "scripts/post-create.sh"),
    ("local-services-compose", "compose", "postgres/init.sql"),
    # two ecosystems
    ("next-app-ci", "pnpm wf:ci", "next.config.js tsconfig.json app/page.tsx"),
    ("flask-api-container", "req docker", "templates/index.html .flake8"),
    ("go-service-container", "go docker", "cmd/api/main.go internal/store/store.go"),
    ("django-pipenv-tests", "pipenv wf:tests", "manage.py shop/settings.py"),
    ("maven-service-build", "maven wf:build", ".mvn/wrapper/maven-wrapper.properties mvnw"),
    ("gradle-library-ci", "gradle wf:ci", "gradle.properties gradlew gradle/wrapper/gradle-wrapper.properties"),
    ("dotnet-orders-api", "csproj:src/Orders.Api/Orders.Api globaljson", "Orders.sln src/Orders.Api/Program.cs"),
    ("blog-theme-submodule", "npm submod", "content/posts/hello.md config.toml"),
    ("helm-charts-repo", "helm:charts/web helm:charts/worker wf:lint", "ct.yaml"),
    ("python-lib-precommit", "poetry precommit", "tests/test_core.py mkdocs.yml"),
    ("uv-cli-ci", "uv wf:ci", "tests/test_cli.py"),
    ("swift-package-tests", "swift wf:tests", "Tests/AppTests/AppTests.swift"),
    ("compose-stack", "compose docker:services/proxy", "nginx/nginx.conf services/proxy/entrypoint.sh"),
    ("node-devcontainer", "npm devc", ".vscode/settings.json .nvmrc"),
    ("phoenix-app-fly", "mix docker", "config/runtime.exs fly.toml"),
    ("react-spa-container", "npm docker", "src/App.tsx nginx.conf"),
    ("rails-api-container", "gem docker", "config/puma.rb app/controllers/health_controller.rb"),
    ("rust-service-container", "cargo docker", "src/main.rs migrations/0001_init.sql"),
    ("spring-maven-container", "maven docker", "src/main/resources/application.properties"),
    ("django-frontend-assets", "req npm:frontend", "frontend/src/index.js manage.py"),
    ("php-library-ci", "composer wf:tests", "phpstan.neon src/Client.php"),
    ("rust-cli-release", "cargo wf:release", "src/main.rs dist-workspace.toml"),
    ("elixir-library-ci", "mix wf:ci", "test/test_helper.exs"),
    ("dotnet-worker-container", "csproj:src/Worker/Worker docker:src/Worker", "Worker.sln"),
    ("dart-package-ci", "pub wf:publish", "CHANGELOG.md lib/src/client.dart"),
    ("ruby-gem-hooks", "gem precommit", "lib/textkit.rb textkit.gemspec"),
    ("go-library-hooks", "go precommit", "parse.go parse_test.go"),
    ("rust-devcontainer", "cargo devc", "src/lib.rs rust-toolchain.toml"),
    ("go-vendored-submodule", "go submod", "third_party/README.md"),
    ("node-app-chart", "npm helm:deploy/chart", "src/index.js"),
    ("uv-worker-container", "uv docker", "src/worker/tasks.py"),
    ("swift-server-container", "swift docker", "Sources/App/routes.swift Public/robots.txt"),
    ("android-web-companion", "gradle npm:webapp", "webapp/src/main.ts app/src/main/AndroidManifest.xml"),
    ("poetry-service-ci", "poetry wf:ci", "src/service/api.py"),
    ("yarn-app-local-db", "yarn compose", "src/db.ts prisma/schema.prisma"),
    # three or more ecosystems
    ("rails-react-ci", "gem yarn wf:ci", "config/routes.rb app/javascript/application.tsx"),
    ("fastapi-uv-container", "uv docker wf:ci", "tests/test_api.py alembic.ini"),
    ("laravel-app", "composer npm docker", "artisan routes/web.php vite.config.js"),
    ("python-setup-hooks", "setuppy precommit wf:tests", "tox.ini tests/test_parse.py"),
    ("phoenix-assets-ci", "mix npm:assets wf:ci", "assets/js/app.js config/config.exs"),
    ("rust-wasm-site", "cargo pnpm:www wf:ci", "www/index.html"),
    ("flutter-cloud-functions", "pub npm:functions wf:build", "firebase.json functions/index.js"),
    ("ios-app-fastlane", "swift gem wf:ci", "fastlane/Fastfile App.xcodeproj/project.pbxproj"),
    ("go-compose-dev", "go compose docker", "migrations/001_init.sql"),
    ("dotnet-lib-sdk-pinned", "csproj:src/Lib/Lib globaljson wf:ci", "Lib.sln Directory.Build.props"),
    ("django-compose", "pipenv docker compose", "manage.py blog/models.py"),
    ("kotlin-devcontainer", "gradle devc docker", "detekt.yml"),
    ("rails-sidekiq", "gem yarn docker compose", "config/sidekiq.yml"),
    ("java-react", "maven:backend yarn:frontend docker:backend compose", "frontend/index.html"),
    ("laravel-helm-deploy", "composer npm helm:deploy/helm wf:deploy", "artisan"),
]


ASK = [
    "Here is every file in a repository, one path per line:\n\n```\n{listing}\n```\n\nWhich `package-ecosystem` values does its `.github/dependabot.yml` need so that Dependabot covers every dependency manifest listed? Reply with the values only, in alphabetical order, separated by commas without spaces.",
    "A teammate asked you to set up Dependabot for this repository. These are all of its files:\n\n```\n{listing}\n```\n\nList the `package-ecosystem` values that the `updates` section of `.github/dependabot.yml` must include to cover all of its dependency manifests. Reply with just the values, in alphabetical order, comma-separated with no spaces.",
]


def under(directory: str, name: str) -> str:
    return f"{directory}/{name}" if directory else name


def build(parts: str, extra: str, case_id: str) -> tuple[list[str], list[str]]:
    files: set[str] = set()
    ecosystems: set[str] = set()
    for token in parts.split():
        kind, _, where = token.partition(":")
        if kind == "wf":
            files.add(f".github/workflows/{where}.yml")
            ecosystems.add("github-actions")
        elif kind == "csproj":
            directory, _, name = where.rpartition("/")
            files.update({under(directory, f"{name}.csproj"), under(directory, "Program.cs")})
            ecosystems.add("nuget")
        elif kind == "helm":
            files.update(under(where, f) for f in ["Chart.yaml", "values.yaml", "templates/deployment.yaml"])
            ecosystems.add("helm")
        elif kind == "devc":
            files.add(".devcontainer/devcontainer.json")
            ecosystems.add("devcontainers")
        elif kind == "submod":
            files.add(".gitmodules")
            ecosystems.add("gitsubmodule")
        elif kind == "precommit":
            files.add(".pre-commit-config.yaml")
            ecosystems.add("pre-commit")
        else:
            ecosystem, manifests, code = PARTS[kind]
            files.update(under(where, f) for f in manifests + code)
            ecosystems.add(ecosystem)
    assert not ({"uv", "pip"} <= ecosystems), f"{case_id}: mixes uv and pip"
    files.update(extra.split())
    # A few repository files nobody would mistake for manifests, chosen by the case's id.
    seed = int(hashlib.sha256(case_id.encode()).hexdigest(), 16)
    files.update(EXTRAS[(seed >> (4 * i)) % len(EXTRAS)] for i in range(3))
    files.add("README.md")
    return sorted(files), sorted(ecosystems)


def wrong_answer(ecosystems: list[str]) -> str:
    for picky in PICKY:
        if picky in ecosystems:
            return ",".join(sorted(WRONG[picky] if e == picky else e for e in ecosystems))
    if len(ecosystems) > 1:
        return ",".join(ecosystems[:-1])
    return WRONG[ecosystems[0]]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    listings = set()
    for n, (case_id, parts, extra) in enumerate(SPECS):
        files, ecosystems = build(parts, extra, case_id)
        listing = "\n".join(files)
        assert listing not in listings, f"{case_id}: same listing as another case"
        listings.add(listing)
        answer = ",".join(ecosystems)
        case = {"prompt": ASK[n % len(ASK)].format(listing=listing), "answer": answer, "wrong": wrong_answer(ecosystems)}
        (OUT / f"{case_id}.json").write_text(json.dumps(case, indent=2) + "\n")
    print(f"{len(SPECS)} Dependabot cases written to {OUT}")


if __name__ == "__main__":
    main()
