# =============================================================================
# ML Python base template — commands to configure, develop, and govern
# AI-assisted projects across Claude Code, OpenCode, Codex, Antigravity,
# and GitHub Copilot.
#
# Main features:
# - Virtual environment management with uv
# - Linting, formatting, typing, and security gates (ruff/mypy/bandit/pytest)
# - Governed skills/agents sync engine (single source: .github/)
# - Template lifecycle: bootstrap new projects + sync from upstream template
# - Docker containerization support
#
# Basic usage:
#   make init NAME=my_project  # Bootstrap a fresh clone as a new project
#   make install               # Set up development environment
#   make format                # Automatically format code
#   make check                 # Read-only quality gate (CI-safe)
#   make sync-skills           # Refresh native skill/agent views + adapters
# =============================================================================

export PYTHON_VERSION=3.11.9
export ENVIRONMENT=localhost
VENV_DIR ?= .venv
KERNEL_NAME=ai-kernel
TEMPLATE_REMOTE ?= template
TEMPLATE_REPO ?= git@github.com:xmartlabs/sdlc-ml-python-template.git
TEMPLATE_BRANCH ?= main

# Declarative skills/adapters sync engine (replaces inline bash projection).
SKILLS_SYNC = uv run python -m ml_python_base.skills_sync

# =============================================================================
# DEVELOPMENT ENVIRONMENT CONFIGURATION
# =============================================================================

# Set up virtual environment and install all dependencies using uv.lock
install:
	@set -e; \
	echo "🚀 Configuring project with uv..."; \
	UV_BIN="$$(command -v uv || true)"; \
	if [ -z "$$UV_BIN" ]; then \
		echo "❌ uv is not installed. Installing..."; \
		curl -LsSf https://astral.sh/uv/install.sh | sh; \
		for candidate in "$$HOME/.local/bin/uv" "$$HOME/.cargo/bin/uv"; do \
			if [ -x "$$candidate" ]; then UV_BIN="$$candidate"; break; fi; \
		done; \
	fi; \
	if [ -z "$$UV_BIN" ]; then \
		echo "❌ Could not find uv after installation. Add it to PATH and retry."; \
		exit 1; \
	fi; \
	echo "✅ Using uv at $$UV_BIN"; \
	echo "📌 Pinning Python version $(PYTHON_VERSION)..."; \
	"$$UV_BIN" python pin $(PYTHON_VERSION); \
	echo "📦 Syncing dependencies (creating .venv if it doesn't exist)..."; \
	"$$UV_BIN" sync --group dev; \
	echo "🔌 Registering Jupyter kernel..."; \
	"$$UV_BIN" run python -m ipykernel install --user --name=$(KERNEL_NAME) --display-name="Python (uv)"; \
	echo "✅ Environment ready! Use 'source .venv/bin/activate' to activate."

# Add a new library to the project (replaces editing requirements.in)
# Usage: make add PKG=tensorflow
add:
	@echo "📦 Adding package $(PKG)..."
	@uv add $(PKG)
	@echo "✅ Package added and lockfile updated."

# Remove a library from the project
# Usage: make remove PKG=tensorflow
remove:
	@echo "🗑️ Removing package $(PKG)..."
	@uv remove $(PKG)
	@echo "✅ Package removed and lockfile updated."

# Generate requirements.txt (for legacy compatibility or simple deployments)
generate-requirements:
	@echo "📋 Exporting requirements.txt from uv.lock..."
	@uv export --format requirements-txt > requirements.txt
	@echo "✅ requirements.txt generated"

# Set up pre-commit hooks (Recommended to run once)
setup-hooks:
	@echo "🪝 Installing pre-commit hooks..."
	@if [ ! -d .venv ]; then make install; fi
	@echo "📦 Syncing dev dependencies required for hooks..."
	@uv sync --group dev
	@. $(VENV_DIR)/bin/activate && pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push
	@echo "✅ Hooks installed!"

# =============================================================================
# CODE QUALITY AND LINTING
# =============================================================================

# Automatically format code with ruff
format:
	@echo "🎨 Formatting code with ruff..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && ruff format src/ tests/ scripts/
	@. $(VENV_DIR)/bin/activate && ruff check --select I --fix src/ tests/ scripts/
	@echo "🧹 Cleaning notebook outputs..."
	@. $(VENV_DIR)/bin/activate && nbstripout notebooks/*.ipynb 2>/dev/null || echo "⚠️  No notebooks found or nbstripout not installed"
	@echo "✅ Code formatted and notebooks cleaned!"

# Check code quality with multiple tools
lint:
	@echo "🔍 Running code quality analysis..."
	@if [ ! -d .venv ]; then make install; fi
	@echo "🚀 Ruff (fast linter)..."
	@. $(VENV_DIR)/bin/activate && ruff check src/ tests/ scripts/
	@echo " Bandit (security)..."
	@. $(VENV_DIR)/bin/activate && bandit -r src/ tests/ scripts/ -f json -o security-report.json -ll -q || true
	@. $(VENV_DIR)/bin/activate && bandit -r src/ tests/ scripts/ -ll || true
	@echo "✅ Quality analysis completed!"

# Check only with ruff (faster for development)
lint-fast:
	@echo "⚡ Fast analysis with ruff..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && ruff check src/ tests/ scripts/
	@echo "✅ Fast analysis completed!"

# Automatically fix linting issues when possible
fix:
	@echo "🔧 Fixing issues automatically..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && ruff check --fix src/ tests/ scripts/ || echo "⚠️  Some issues remain for manual review."
	@. $(VENV_DIR)/bin/activate && ruff format src/ tests/ scripts/
	@echo "🧹 Cleaning notebook outputs..."
	@. $(VENV_DIR)/bin/activate && nbstripout notebooks/*.ipynb 2>/dev/null || echo "⚠️  No notebooks found or nbstripout not installed"
	@echo "✅ Code formatted and cleanups applied!"

# Fix issues aggressively (includes unsafe fixes)
fix-force:
	@echo "🚨 Applying aggressive fixes (unsafe)..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && ruff check --fix --unsafe-fixes src/ tests/ scripts/ || echo "⚠️  Issues remain."
	@. $(VENV_DIR)/bin/activate && ruff format src/ tests/ scripts/
	@echo "✅ Aggressive fixes applied!"

# =============================================================================
# SYSTEM TESTING
# =============================================================================

# Run all tests with coverage; fail on test/collection errors without editing code.
test:
	@echo "🧪 Running tests with coverage..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src pytest tests/ -n auto --cov=src --cov-report=html --cov-report=term-missing
	@echo "✅ Tests completed! See report in htmlcov/index.html"

# Run specific tests
test-unit:
	@echo "🧪 Running unit tests..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src pytest tests/ -m "not integration" -v

# Deterministic integration tests; live Docker/model smoke checks stay separate.
.PHONY: test-integration
test-integration:
	@echo "🧪 Running integration tests..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src pytest tests/ -m integration -v

# =============================================================================
# OPENCODE RUNTIME (self-hosted / cloud, configured via .env)
# =============================================================================

# Launch the opencode TUI with .env loaded so opencode.json {env:...} resolves.
# Installs opencode-conductor-plugin into the global opencode config dir on first run.
# Before launching, scripts/opencode_context.py reads the context window each
# self-hosted model in .env is serving (LM Studio / Ollama) and exports an
# OPENCODE_CONFIG_CONTENT overlay declaring it, so opencode compacts inside the
# served window instead of overflowing it (ADR-0063). HARNESS_LAB_CONTEXT_AUTODETECT=0
# skips the probe.
opencode:
	@command -v opencode >/dev/null 2>&1 || { echo "❌ opencode not found. Install: brew install anomalyco/tap/opencode"; exit 1; }
	@[ -f .env ] || echo "⚠️  no .env found — copy .env.example to .env and edit (or use 'opencode auth login' / the /models picker)."
	@if [ ! -d "$$HOME/.config/opencode/node_modules/opencode-conductor-plugin" ]; then \
	  echo "🔌 Installing opencode-conductor-plugin..."; \
	  npm install --prefix "$$HOME/.config/opencode" opencode-conductor-plugin; \
	fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	eval "$$(uv run python scripts/opencode_context.py)"; opencode

# Start a benchmark run: register, create workspace, inject prompt, launch opencode.
# Usage: make bench-start RUN=tetris-v1-A-002 [KEY=sk-xxx]
bench-start:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: make bench-start RUN=tetris-v1-A-002"; exit 1; }
	@command -v opencode >/dev/null 2>&1 || { echo "❌ opencode not found. Install: brew install anomalyco/tap/opencode"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_start.py --run $(RUN) $(if $(KEY),--key $(KEY),)

# Close a benchmark run (legacy CLI lane): save artifacts, update runs.yaml, commit, clean workspace.
# Usage: make bench-close RUN=tetris-v1-A-002 SCORE=5 INTERVENTIONS=0 [NOTES="texto"]
bench-close:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: make bench-close RUN=tetris-v1-A-002 SCORE=5 INTERVENTIONS=0"; exit 1; }
	@[ -n "$(SCORE)" ] || { echo "❌ SCORE is required (0-10)."; exit 1; }
	@[ -n "$(INTERVENTIONS)" ] || { echo "❌ INTERVENTIONS is required (0, 1, 2...)."; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_close.py --run $(RUN) --score $(SCORE) \
	  --interventions $(INTERVENTIONS) $(if $(NOTES),--notes "$(NOTES)",)


# Run a benchmark end-to-end: prepare workspace, execute, optionally score and close.
# Usage: make bench-run CASE=tetris-v1 RUN=tetris-v1-A-003 PROMPT=incremental \
#          EXECUTOR_MODEL=gateway/lmstudio-qwen3.6-35b-build SCORE_MODE=interactive
#
# Multi-step (auto-chain up to N opencode sessions):
#   make bench-run ... MAX_STEPS=6 SCORE_MODE=interactive
#
# Resume an interrupted run (skip workspace existence check):
#   make bench-run ... RESUME=1
#
# Dry run (print what would happen, write nothing):
#   make bench-run ... DRY_RUN=1
#
# Reasoning effort for a claude-harness run (ADR-0081; low|medium|high|xhigh|max):
#   make bench-run ... EXECUTOR_EFFORT=high
bench-run:
	@[ -n "$(CASE)" ] || { echo "❌ CASE is required. Example: CASE=tetris-v1"; exit 1; }
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v1-A-003"; exit 1; }
	@command -v opencode >/dev/null 2>&1 || { echo "❌ opencode not found. Install: brew install anomalyco/tap/opencode"; exit 1; }
	@if [ ! -d "$$HOME/.config/opencode/node_modules/opencode-conductor-plugin" ]; then \
	  echo "🔌 Installing opencode-conductor-plugin..."; \
	  npm install --prefix "$$HOME/.config/opencode" opencode-conductor-plugin; \
	fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_run.py \
		--case $(CASE) \
		--run $(RUN) \
		$(if $(PROMPT),--prompt $(PROMPT),) \
		$(if $(PLANNER_MODEL),--planner-model $(PLANNER_MODEL),) \
		$(if $(EXECUTOR_MODEL),--executor-model $(EXECUTOR_MODEL),) \
		$(if $(EXECUTOR_EFFORT),--executor-effort $(EXECUTOR_EFFORT),) \
		$(if $(SCORE_MODE),--score-mode $(SCORE_MODE),) \
		$(if $(SCORE),--score $(SCORE),) \
		$(if $(INTERVENTIONS),--interventions $(INTERVENTIONS),) \
		$(if $(NOTES),--notes "$(NOTES)",) \
		$(if $(MAX_STEPS),--max-steps $(MAX_STEPS),) \
		$(if $(RESUME),--resume,) \
		$(if $(CREATE_KEY),--create-litellm-key,) \
		$(if $(DRY_RUN),--dry-run,)

# Audit the behavior of a completed run: an LLM reads data/runs/<id>/ artifacts
# (logs, diff, usage, score) and writes a descriptive diagnostic to audit.md.
# Usage: make bench-audit RUN=tetris-v1-K-001 [AUDITOR_MODEL=gateway/gpt-5.5] [DRY_RUN=1]
bench-audit:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v2-K-001"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_audit.py \
		--run $(RUN) \
		$(if $(AUDITOR_MODEL),--auditor-model $(AUDITOR_MODEL),) \
		$(if $(DRY_RUN),--dry-run,)

# Continuous-improvement cycle: synthesize GitHub improvement issues from a run's
# audit. Default is dry-run (writes an editable proposals file); CREATE=1 files
# them via gh. Requires an audit for the run + gh authenticated.
# Usage: make improve RUN=tetris-v1-K-004 [CREATE=1] [IMPROVE_MODEL=gateway/gpt-5.5]
improve:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v1-K-004"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	$(LAB_PY) scripts/lab_improve.py \
		--run $(RUN) \
		$(if $(IMPROVE_MODEL),--model $(IMPROVE_MODEL),) \
		$(if $(IMPROVE_STRICTNESS),--strictness $(IMPROVE_STRICTNESS),) \
		$(if $(IMPROVE_FORCE),--force,) \
		$(if $(CREATE),--create,)

# Draft a versioned HEP proposal from a run's audit and print a sanitized public
# issue preview. Writes data/harness-proposals/<year>/<id>.yaml (unless DRY_RUN=1).
# Refuses unless the problem repeats in other runs under the same condition
# (ADR-0109): queue them with harness-reproduce, or pass SKIP_REPRODUCTION=1.
# Usage: make harness-proposal RUN=<id> [IMPROVE_MODEL=...] [DRY_RUN=1] [SKIP_REPRODUCTION=1] [FORCE=1]
harness-proposal:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=systematic-debugging-v1-K-003"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/harness_lifecycle.py proposal \
		--run $(RUN) \
		$(if $(IMPROVE_MODEL),--model $(IMPROVE_MODEL),) \
		$(if $(SKIP_REPRODUCTION),--skip-reproduction,) \
		$(if $(FORCE),--force,) \
		$(if $(DRY_RUN),--dry-run,)

# Queue REPS more runs under a run's exact condition, so harness-proposal can tell
# a repeating problem from a fluke (ADR-0109). Needs the lab stack running.
# Usage: make harness-reproduce RUN=<id> [REPS=2]
harness-reproduce:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v2-K-053"; exit 1; }
	@uv run python scripts/harness_lifecycle.py reproduce --run $(RUN) --reps $(or $(REPS),2)

# Preview or file the sanitized public issue for a reviewed proposal. Issue
# creation is idempotent and links back to the proposal.
# Usage: make harness-proposal-issue PROPOSAL=HEP-2026-001 [CREATE=1] [DRY_RUN=1]
harness-proposal-issue:
	@[ -n "$(PROPOSAL)" ] || { echo "❌ PROPOSAL is required. Example: PROPOSAL=HEP-2026-001"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/harness_lifecycle.py proposal-issue \
		--proposal $(PROPOSAL) \
		$(if $(CREATE),--create,) \
		$(if $(DRY_RUN),--dry-run,)

# Measure a proposal: read a baseline-vs-candidate experiment from the running
# lab API and append its outcome (fixed/broken cases, criteria per arm, verdict)
# to the HEP. Rejected proposals stay on disk as failed attempts (ADR-0108).
# Usage: make harness-proposal-outcome PROPOSAL=HEP-2026-001 EXPERIMENT=<id> [CONTROL=..] [TREATMENT=..] [DRY_RUN=1]
harness-proposal-outcome:
	@[ -n "$(PROPOSAL)" ] || { echo "❌ PROPOSAL is required. Example: PROPOSAL=HEP-2026-001"; exit 1; }
	@[ -n "$(EXPERIMENT)" ] || { echo "❌ EXPERIMENT is required."; exit 1; }
	@uv run python scripts/harness_lifecycle.py proposal-outcome \
		--proposal $(PROPOSAL) \
		--experiment $(EXPERIMENT) \
		$(if $(CONTROL),--control $(CONTROL),) \
		$(if $(TREATMENT),--treatment $(TREATMENT),) \
		$(if $(DRY_RUN),--dry-run,)

# Show installed template version, latest release, drift, and compatibility.
# Read-only; needs the `template` remote (make template-remote-setup).
harness-status:
	@uv run python scripts/harness_lifecycle.py status

# Record a template release as the installed harness: writes .harness-version.yaml
# so every run from now on carries template_ref=<REF> (ADR-0052). Rollback is
# adopting the previous ref. Usage: make harness-adopt REF=v0.4.0
harness-adopt:
	@[ -n "$(REF)" ] || { echo "❌ REF is required. Example: REF=v0.4.0"; exit 1; }
	@uv run python scripts/harness_lifecycle.py adopt --ref $(REF)

# Read-only diff of an immutable candidate release (governance changes + blockers).
# Works with a dirty tree; writes nothing. Usage: make harness-sync-preview REF=v0.3.0
harness-sync-preview:
	@[ -n "$(REF)" ] || { echo "❌ REF is required. Example: REF=v0.3.0"; exit 1; }
	@uv run python scripts/harness_lifecycle.py sync-preview --ref $(REF)

# Prepare an immutable release candidate in an ISOLATED git worktree (main is
# never touched). Refuses a dirty main and forbidden-path changes; holds a lock.
# Usage: make harness-sync-branch REF=v0.3.0
harness-sync-branch:
	@[ -n "$(REF)" ] || { echo "❌ REF is required. Example: REF=v0.3.0"; exit 1; }
	@uv run python scripts/harness_lifecycle.py sync-branch --ref $(REF)

# Remove a candidate worktree and its branch. Usage: make harness-sync-clean REF=v0.3.0
harness-sync-clean:
	@[ -n "$(REF)" ] || { echo "❌ REF is required. Example: REF=v0.3.0"; exit 1; }
	@uv run python scripts/harness_lifecycle.py sync-clean --ref $(REF)

# Reconcile opencode.json's gateway models from the live LiteLLM gateway, so a
# model added to the gateway becomes selectable and routable without editing
# opencode.json by hand. Preserves labels/order; appends new, drops removed.
# Usage: make sync-gateway-models [DRY_RUN=1]
sync-gateway-models:
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/sync_gateway_models.py \
		$(if $(DRY_RUN),--dry-run,)

# Protect the web UI with a single admin password (ADR-0015). Writes a PBKDF2
# hash plus a session secret into .env; applies to the next request, no restart.
# Usage:
#   make set-password              # prompt twice, hidden
#   make set-password OFF=1        # back to open mode (no authentication)
#   make set-password ROTATE=1     # also invalidate every existing session
set-password:
	@uv run python scripts/set_admin_password.py \
		$(if $(OFF),--off,) \
		$(if $(ROTATE),--rotate-secret,)

# Prepare a human-driven Antigravity run: register, workspace, prompt, capture
# templates. Does NOT touch the opencode flow. Open Antigravity by hand, then close.
# Usage: make bench-antigravity RUN=tetris-v1-N-001 [PROMPT=sdlc] [BENCHMARK=tetris-v1]
bench-antigravity:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v1-N-001"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_antigravity.py \
		--run $(RUN) \
		$(if $(PROMPT),--prompt $(PROMPT),) \
		$(if $(BENCHMARK),--benchmark $(BENCHMARK),)

# Prescriptive audit of the .agents (Antigravity/Gemini) rules from a run: an LLM
# reads the run evidence vs the current rules and proposes edits to GEMINI.md/skills.
# Writes data/runs/<id>/agents_audit.md.
# Usage: make bench-agents-audit RUN=tetris-v1-N-001 [AUDITOR_MODEL=gpt-5.5] [DRY_RUN=1]
bench-agents-audit:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v1-N-001"; exit 1; }
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/bench_agents_audit.py \
		--run $(RUN) \
		$(if $(AUDITOR_MODEL),--auditor-model $(AUDITOR_MODEL),) \
		$(if $(DRY_RUN),--dry-run,)

# Reset one run or all runs in a case back to pending so they can be re-run.
# Usage:
#   make bench-reset RUN=tetris-v1-A-003           # reset one run to pending
#   make bench-reset CASE=tetris-v1                # reset ALL runs in a case to pending
#   make bench-reset RUN=tetris-v1-A-003 CLEAN=1   # also wipe data/runs/<id>/ and workspace/
#   make bench-reset CASE=tetris-v1 CLEAN=1        # nuclear: reset all + wipe all artifacts
#   add FORCE=1 to skip confirmation prompts
bench-reset:
	@[ -n "$(RUN)$(CASE)" ] || { echo "❌ RUN or CASE is required."; exit 1; }
	@uv run python scripts/bench_reset.py \
		$(if $(RUN),--run $(RUN),) \
		$(if $(CASE),--case $(CASE),) \
		$(if $(CLEAN),--clean,) \
		$(if $(FORCE),--force,)

# Verify opencode is installed and the configured local endpoints are reachable.
opencode-doctor:
	@set -a; [ -f .env ] && . ./.env; set +a; \
	if command -v opencode >/dev/null 2>&1; then echo "✅ opencode: $$(opencode --version 2>/dev/null || echo installed)"; \
	else echo "❌ opencode not installed (brew install anomalyco/tap/opencode)"; fi; \
	for pair in "Ollama=$$OLLAMA_BASE_URL" "LM_Studio=$$LMSTUDIO_BASE_URL"; do \
	  name=$${pair%%=*}; url=$${pair#*=}; \
	  if [ -z "$$url" ]; then echo "–  $$name: not configured in .env"; continue; fi; \
	  if curl -fsS --max-time 4 "$$url/models" >/dev/null 2>&1; then echo "✅ $$name reachable: $$url"; \
	  else echo "❌ $$name unreachable: $$url (is the host up and the server listening?)"; fi; \
	done; \
	if [ -n "$$GATEWAY_BASE_URL" ]; then \
	  if curl -fsS --max-time 4 "$$GATEWAY_BASE_URL/models" -H "Authorization: Bearer $$GATEWAY_TOKEN" >/dev/null 2>&1; then echo "✅ AI Gateway reachable: $$GATEWAY_BASE_URL"; \
	  else echo "❌ AI Gateway unreachable: $$GATEWAY_BASE_URL (is 'docker compose up' running on :4000 and GATEWAY_TOKEN correct?)"; fi; \
	else echo "–  AI Gateway: GATEWAY_BASE_URL not set in .env (using direct ollama/lmstudio providers)"; fi

# =============================================================================
# DOCKER BUILD AND DEPLOYMENT
# =============================================================================

# Docker configuration variables
IMG_NAME ?= ml-python-base
IMAGE_TAG ?= latest
CONTAINER_NAME ?= ml-python-base-server
API_PORT ?= 8009

# Enable Docker BuildKit
export DOCKER_BUILDKIT=1

# Build API Docker image
build-api:
	@echo "🔨 Building FastAPI Docker image (using Dockerfile.api)..."
	@docker build --platform=linux/amd64 -t ${IMG_NAME}:${IMAGE_TAG} -f Dockerfile.api .
	@echo "✅ FastAPI Docker image built successfully!"

# Run Docker container
run-api-docker:
	@echo "🚀 Running Docker container..."
	@docker run --platform=linux/amd64 -e ENV=production -d -p ${API_PORT}:8008 --env-file .env ${IMG_NAME}:${IMAGE_TAG}
	@echo "✅ Docker container running at http://localhost:${API_PORT}!"

# Build without cache
build-fresh:
	@echo "🔨 Building Docker image without cache..."
	@docker build --no-cache --platform=linux/amd64 -t ${IMG_NAME}:${IMAGE_TAG} -f Dockerfile.api .
	@echo "✅ Docker image built successfully!"

# Local web app stack (dev): builds the per-run runner image first, then starts
# api + celery worker + redis + the Vite dev server.
app-up:
	@echo "🚀 Starting local web app stack..."
	@mkdir -p "$(AUTH_DIR)" && chmod 700 "$(AUTH_DIR)"
	@docker compose build runner sandbox
	@# The three workers share one image (harness-lab-worker:latest). `up --build`
	@# built it once per worker, in parallel, and the second export failed with
	@# "already exists". Build each image once, then start without building.
	@docker compose --profile dev build api worker frontend game-runtime
	@docker compose --profile dev up -d api worker worker-parallel worker-interactive redis frontend
	@if [ "$$HARNESS_LAB_API_BIND_ADDR" = "0.0.0.0" ] \
		&& ! grep -qs '^HARNESS_LAB_ADMIN_PASSWORD_HASH=.\+' .env; then \
		echo "⚠️  API published on 0.0.0.0:$${HARNESS_LAB_API_PORT:-8009} with NO authentication —"; \
		echo "    anyone on your network can start runs, which execute code."; \
		echo "    Run: make set-password"; \
	fi
	@# The 3D cases run in their own Godot image (ADR-0078), ~6.5 GB, which
	@# app-up does not build. Say so here rather than in a failed run.
	@if ls benchmarks/*3d*/task.yaml >/dev/null 2>&1 \
		&& ! docker image inspect harness-lab-runner-godot:latest >/dev/null 2>&1; then \
		echo "ℹ️  The 3D cases (chess3d, racing3d, opencity3d) need their Godot image, not built yet."; \
		echo "    Build it once with: make images-3d   (a few minutes; the run preflight refuses them until then)"; \
	fi
	@$(MAKE) --no-print-directory terminal-helper-start

# Stop the dev stack. Containers are removed; named volumes and everything
# under data/ survive, so `make app-up` brings the same lab back.
#
# Required before any host-side command that rewrites data/app/harness_lab.db
# (`make app-reset-db`, restoring a backup) — see the guard on app-reset-db.
app-down:
	@echo "🛑 Stopping local web app stack..."
	@docker compose --profile dev down
	@$(MAKE) --no-print-directory terminal-helper-stop
	@echo "✅ Stack stopped. 'make app-up' to start it again."

# Always-on stack (prod, ADR-0019): the SPA is baked into nginx, which also
# fronts /api, so the browser sees one origin on :8080. The API is pinned to
# loopback — nginx is the only LAN entrance. Services restart with the host.
#
# The UI itself binds to 127.0.0.1 unless HARNESS_LAB_BIND_ADDR says otherwise;
# set it to 0.0.0.0 in .env *after* `make set-password`, never before.
app-up-prod:
	@echo "🚀 Starting always-on stack (nginx :8080)..."
	@grep -qs '^HARNESS_LAB_ADMIN_PASSWORD_HASH=.\+' .env \
		|| echo "⚠️  No admin password set — the UI is open. Run: make set-password"
	@docker compose build runner sandbox
	@docker compose --profile prod build api worker frontend-prod game-runtime
	@HARNESS_LAB_API_BIND_ADDR=127.0.0.1 \
		docker compose --profile prod up -d api worker worker-parallel worker-interactive redis frontend-prod
	@$(MAKE) --no-print-directory terminal-helper-start
	@echo "✅ http://localhost:8080 (set HARNESS_LAB_BIND_ADDR=0.0.0.0 for LAN access)"

app-down-prod:
	@echo "🛑 Stopping always-on stack..."
	@docker compose --profile prod down
	@$(MAKE) --no-print-directory terminal-helper-stop

# "Open in terminal" on a library export (ADR-0114). The API runs in Docker and
# cannot start a program on the host, so this stdlib-only helper runs on the
# host, on loopback, and opens the default terminal in a data/exports/ folder.
# app-up / app-up-prod start it and app-down / app-down-prod stop it. It does
# not restart with the host the way the containers do; run
# `make terminal-helper-start` again after a reboot.
#
# Its address and token go to $(AUTH_DIR)/terminal-helper.json: outside the
# repository, which every run's container mounts, and read-only in the API's.
TERMINAL_HELPER = src/harness_lab_app/terminal_helper.py --auth-dir "$(AUTH_DIR)"
TERMINAL_HELPER_PY = $(if $(wildcard $(VENV_DIR)/bin/python),$(VENV_DIR)/bin/python,python3)
.PHONY: terminal-helper terminal-helper-start terminal-helper-stop terminal-helper-status
terminal-helper:
	@mkdir -p "$(AUTH_DIR)" && chmod 700 "$(AUTH_DIR)"
	@$(TERMINAL_HELPER_PY) $(TERMINAL_HELPER)

terminal-helper-start:
	@mkdir -p data/app "$(AUTH_DIR)" && chmod 700 "$(AUTH_DIR)"
	@nohup $(TERMINAL_HELPER_PY) $(TERMINAL_HELPER) --detach >> data/app/terminal-helper.log 2>&1 &
	@for i in 1 2 3 4 5 6 7 8 9 10; do \
		if $(TERMINAL_HELPER_PY) $(TERMINAL_HELPER) --status >/dev/null 2>&1; then \
			echo "🖥️  Terminal helper running: library exports can open in a terminal."; exit 0; \
		fi; \
		sleep 0.5; \
	done; \
	echo "⚠️  The terminal helper did not start; see data/app/terminal-helper.log"

terminal-helper-stop:
	@$(TERMINAL_HELPER_PY) $(TERMINAL_HELPER) --stop >/dev/null 2>&1 || true

terminal-helper-status:
	@$(TERMINAL_HELPER_PY) $(TERMINAL_HELPER) --status

# Snapshot the state the lab cannot regenerate: the database, run artifacts,
# staged skills and .env. Everything else is rebuildable from git.
BACKUP_DIR ?= backups
BACKUP_PATHS = .env data/app data/runs data/skills_staging data/reference
backup:
	@mkdir -p $(BACKUP_DIR)
	@paths=""; for p in $(BACKUP_PATHS); do [ -e "$$p" ] && paths="$$paths $$p"; done; \
		[ -n "$$paths" ] || { echo "nothing to back up"; exit 1; }; \
		archive=$(BACKUP_DIR)/harness-lab-$$(date +%Y%m%d-%H%M%S).tar.gz; \
		tar czf "$$archive" --exclude='data/runs/*/workspace' \
			--exclude='data/runs/*/agy-home' --exclude='data/runs/*/agy-exchange' \
			--exclude='data/runs/*/session' $$paths; \
		echo "✅ $$archive ($$(du -h "$$archive" | cut -f1))"

# Host mode: run the worker/API on the HOST with the subprocess backend so the
# codex/claude harnesses drive your host CLI's interactive/native auth. This is an
# ALTERNATIVE — `make app-up` already runs every harness (including claude) inside
# the runner container, with claude auth supplied via .env (CLAUDE_CODE_OAUTH_TOKEN
# or ANTHROPIC_API_KEY). Use host mode only when you'd rather reuse the host CLI's
# existing session. See docs/harness-adapters.md.
#
# One command: `make app-host` (worker + API + frontend + redis together).
# Or run each piece in its own terminal:
#   1. make app-worker-host      # Celery worker on the host (+ a local redis)
#   2. make app-api-host         # web API on the host, subprocess backend
#   3. cd frontend && VITE_API_TARGET=http://localhost:8009 npm run dev
_HOST_ENV = HARNESS_LAB_REPO_ROOT=$(PWD) \
	HARNESS_LAB_DATABASE_URL=sqlite:///$(PWD)/data/app/harness_lab.db \
	HARNESS_LAB_REDIS_URL=redis://localhost:6379/0 \
	HARNESS_LAB_EXECUTION_BACKEND=subprocess

app-worker-host:
	@if [ ! -d .venv ]; then make install; fi
	@docker ps --format '{{.Names}}' | grep -q '^harness-lab-redis-host$$' || \
		docker run -d --rm --name harness-lab-redis-host -p 6379:6379 redis:7-alpine >/dev/null
	@echo "🧑‍💻 Celery worker on host (subprocess backend — codex/claude ready)…"
	@. $(VENV_DIR)/bin/activate && $(_HOST_ENV) \
		celery -A harness_lab_app.celery_app worker -Q runs,interactive --loglevel=info --concurrency=1

app-api-host:
	@if [ ! -d .venv ]; then make install; fi
	@echo "🧑‍💻 Web API on host (subprocess backend) at :8009…"
	@. $(VENV_DIR)/bin/activate && $(_HOST_ENV) \
		uvicorn harness_lab_app.api:app --host 0.0.0.0 --port 8009 --reload

# Subscription logins for the codex / gemini harnesses (ADR-0094). Each CLI
# keeps its session in its own directory under AUTH_DIR, outside the repo; a
# run mounts only its own provider's. The official CLI performs the login:
# nothing here reads, copies or prints a token.
AUTH_DIR ?= $(or $(HARNESS_LAB_AUTH_DIR),$(HOME)/.harness-lab/auth)
_AUTH_PY = $(VENV_DIR)/bin/python -c

auth-codex:
	@if ! command -v codex >/dev/null 2>&1; then echo "❌ codex CLI not found — npm install -g @openai/codex@0.171.0"; exit 1; fi
	@HARNESS_LAB_AUTH_DIR="$(AUTH_DIR)" $(_AUTH_PY) 'from harness_lab_app.native_auth import ensure_session_dir as e; print(e("codex"))' >/dev/null
	@echo "🔐 Codex: sign in with your ChatGPT plan (device code; works headless)."
	@echo "   Session: $(AUTH_DIR)/codex  (never ~/.codex)"
	@CODEX_HOME="$(AUTH_DIR)/codex" codex login --device-auth
	@CODEX_HOME="$(AUTH_DIR)/codex" codex login status

auth-gemini:
	@if ! command -v gemini >/dev/null 2>&1; then echo "❌ gemini CLI not found — npm install -g @google/gemini-cli@0.70.0"; exit 1; fi
	@HARNESS_LAB_AUTH_DIR="$(AUTH_DIR)" $(_AUTH_PY) 'from harness_lab_app.native_auth import ensure_session_dir as e; print(e("gemini"))' >/dev/null
	@echo "🔐 Gemini CLI: choose 'Sign in with Google' (Google AI Pro/Ultra account),"
	@echo "   open the printed URL, paste the code back, then type /quit."
	@echo "   Session: $(AUTH_DIR)/gemini/.gemini  (never ~/.gemini)"
	@GEMINI_CLI_HOME="$(AUTH_DIR)/gemini" NO_BROWSER=true GOOGLE_GENAI_USE_GCA=true \
		env -u GEMINI_API_KEY -u GOOGLE_API_KEY gemini

auth-status:
	@HARNESS_LAB_AUTH_DIR="$(AUTH_DIR)" $(_AUTH_PY) 'import json; from harness_lab_app.native_auth import session_status as s; print(json.dumps([s("codex"), s("gemini")], indent=2))'

# One command for host mode: redis + worker + API + frontend together, so the
# codex/claude harnesses run against your host CLIs. Ctrl-C stops everything.
app-host:
	@if [ ! -d .venv ]; then make install; fi
	@[ -d frontend/node_modules ] || (cd frontend && npm install)
	@docker ps --format '{{.Names}}' | grep -q '^harness-lab-redis-host$$' || \
		docker run -d --rm --name harness-lab-redis-host -p 6379:6379 redis:7-alpine >/dev/null
	@echo "🧑‍💻 Host mode (codex/claude ready): worker + API + frontend. Ctrl-C stops all."
	@. $(VENV_DIR)/bin/activate; \
		$(_HOST_ENV) celery -A harness_lab_app.celery_app worker -Q runs,interactive --loglevel=info --concurrency=1 & \
		worker_pid=$$!; \
		$(_HOST_ENV) uvicorn harness_lab_app.api:app --host 0.0.0.0 --port 8009 & \
		api_pid=$$!; \
		trap "kill $$worker_pid $$api_pid 2>/dev/null" EXIT INT TERM; \
		cd frontend && VITE_API_TARGET=http://localhost:8009 npm run dev

# Build only the per-run validation sandbox image (web terminal / noVNC desktop).
sandbox-build:
	@echo "🧰 Building sandbox image (ttyd + Xvfb + noVNC)..."
	@docker compose build sandbox

# Images for 3D game cases (ADR-0078): runner + sandbox with the Godot engine.
# Only the cases that name them use them; `make app-up` never builds them.
images-3d:
	@echo "🎮 Building the 3D game images (runner + sandbox with Godot)..."
	@docker image inspect harness-lab-runner:latest >/dev/null 2>&1 || docker compose build runner
	@docker image inspect harness-lab-sandbox:latest >/dev/null 2>&1 || docker compose build sandbox
	@docker compose build runner-godot sandbox-godot
	@docker run --rm --network none harness-lab-runner-godot:latest godot --headless --version

# Smoke-test the runner image directly against the host gateway (no Celery):
# proves opencode-in-container can reach LiteLLM/LM Studio on the host.
# Usage: make app-runner-smoke RUN=tetris-v2-K-001 [PROMPT=sdlc] [MAX_STEPS=10] \
#          [EXECUTOR_MODEL=gateway/lmstudio-qwen3.6-35b-build] [DRY_RUN=1]
app-runner-smoke:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v2-K-001"; exit 1; }
	@[ -f .env ] || echo "⚠️  no .env found — gateway env vars will be empty inside the container."
	@docker compose build runner
	@tmp_env=$$(mktemp); \
	  [ -f .env ] && sed -e 's/localhost/host.docker.internal/g' -e 's/127\.0\.0\.1/host.docker.internal/g' .env > $$tmp_env; \
	  docker run --rm -v "$$PWD":/app -w /app \
	    $$( [ -s $$tmp_env ] && echo --env-file $$tmp_env ) \
	    -e PYTHONUNBUFFERED=1 \
	    --add-host host.docker.internal:host-gateway \
	    harness-lab-runner:latest \
	    /opt/venv/bin/python scripts/bench_run.py \
	      --case $(if $(CASE),$(CASE),tetris-v2) \
	      --run $(RUN) \
	      $(if $(PROMPT),--prompt $(PROMPT),) \
	      $(if $(EXECUTOR_MODEL),--executor-model $(EXECUTOR_MODEL),) \
	      $(if $(MAX_STEPS),--max-steps $(MAX_STEPS),) \
	      --score-mode manual \
	      $(if $(DRY_RUN),--dry-run,); \
	  status=$$?; rm -f $$tmp_env; exit $$status

app-test:
	@echo "🧪 Running frontend type/build validation..."
	@cd frontend && npm ci --no-audit --no-fund && npm run build

app-smoke-test:
	@echo "🧪 Running Docker smoke test..."
	@chmod +x scripts/smoke_test_docker.sh
	@./scripts/smoke_test_docker.sh

# Create the harness ladder (ADR-0051): four single-factor experiments, one
# family, one (harness, model) pair. Add LAUNCH=1 to queue the runs.
# Usage: make ladder MODEL=claude-haiku-4-5-20251001 [CASES="tetris-v2" HARNESS=claude REPS=2 LAUNCH=1]
# CASES defaults to every active case; REPS defaults to 2 (a judgement).
ladder:
	@[ -n "$(MODEL)" ] || { echo "❌ MODEL is required. Example: MODEL=claude-haiku-4-5-20251001"; exit 1; }
	@$(LAB_PY) scripts/ladder.py $(if $(CASES),--cases $(CASES),) --model $(MODEL) --harness $(or $(HARNESS),claude) --reps $(or $(REPS),2) $(if $(LAUNCH),--launch,)

# Lab scripts that open the database run inside the api container while the
# stack is up: on the Docker Desktop bind mount, SQLite's WAL index is not shared
# between the host and the containers. With the stack down they run on the host.
# An explicit HARNESS_LAB_DATABASE_URL (e.g. a scratch copy) always runs on the
# host: the container would ignore it and write to the live lab database.
# Usage in a recipe: @$(LAB_PY) scripts/foo.py --flag ...
LAB_PY = py="uv run python"; [ -z "$$HARNESS_LAB_DATABASE_URL" ] && docker compose ps --services --filter status=running 2>/dev/null | grep -qx api && py="docker compose exec -T api python"; $$py

# Leave-one-out pruning (ADR-0076): full harness vs the same harness minus one
# skill, per skill. The summary says removable / keep / inconclusive per skill.
# Without ITEMS, the skills the per-step reward credits least are tried first.
# GROUP=1 (ADR-0085) removes the items together in one arm; without ITEMS it
# takes every skill no measured run ever opened (see `make skill-census`).
# ALL=1 removes the whole catalog in one arm: does this model need skills at all?
# Usage: make prune MODEL=claude-haiku-4-5-20251001 CASES="tetris-v2 cli-textstats-v1 clinic-slots-t1" [ITEMS="a b" TOP=4 REPS=3 HARNESS=claude GROUP=1 ALL=1 PROMPT=default LAUNCH=1]
prune:
	@[ -n "$(MODEL)" ] || { echo "❌ MODEL is required. Example: MODEL=claude-haiku-4-5-20251001"; exit 1; }
	@[ -n "$(CASES)" ] || { echo "❌ CASES is required (3+ cases for a verdict)."; exit 1; }
	@$(LAB_PY) scripts/prune.py --cases $(CASES) --model $(MODEL) --harness $(or $(HARNESS),claude) --reps $(or $(REPS),3) --top $(or $(TOP),4) $(if $(ITEMS),--items $(ITEMS),) $(if $(GROUP),--group,) $(if $(ALL),--group --all,) $(if $(PROMPT),--prompt $(PROMPT),) $(if $(LAUNCH),--launch,)

# Skill census (ADR-0085): which skills each model / case / harness opens, with
# what each skill costs to carry. Read-only. Runs inside the api container when
# the stack is up — the lab DB must not be opened from the host across the
# Docker Desktop bind mount.
# Usage: make skill-census [BY=model|case|harness] [JSON=1]
skill-census:
	@$(LAB_PY) scripts/skill_census.py --by $(or $(BY),model) $(if $(JSON),--json,)

# Read-only readiness checklist before a demo: docker, credential (names only),
# API and cases. Writes nothing. Usage: make demo-check [API=http://localhost:8009]
demo-check:
	@uv run python scripts/demo_check.py $(API)

# Deterministic harness checks on any local git repo — no stack, no model.
# Exits 1 when a check fails. Usage: make harness-check REPO=../my-project [REF=main]
harness-check:
	@[ -n "$(REPO)" ] || { echo "❌ REPO is required. Example: REPO=../my-project"; exit 1; }
	@uv run python scripts/harness_check.py --repo '$(REPO)' $(if $(REF),--ref '$(REF)',)

# Carry the lab's harness — or just some skills — into your own repository
# (ADR-0072). Previews by default; APPLY=1 writes. Refuses uncommitted work.
# Usage: make harness-export REPO=../my-project [TOOL=claude] [SKILLS=a,b] [GOVERNANCE=0] [APPLY=1]
#        make harness-export LIST=1   # the skill names you can export
harness-export:
	@if [ -n "$(LIST)" ]; then uv run python scripts/harness_export.py --list; exit 0; fi; \
	[ -n "$(REPO)" ] || { echo "❌ REPO is required. Example: REPO=../my-project (or LIST=1 for the skill names)"; exit 1; }
	@uv run python scripts/harness_export.py --repo '$(REPO)' --tool '$(or $(TOOL),claude)' \
		$(if $(SKILLS),--skills '$(SKILLS)',) $(if $(filter 0,$(GOVERNANCE)),--no-governance,) \
		$(if $(APPLY),--apply,)

# Import a hand-authored benchmark case from its task.yaml (idempotent).
# Usage: make case-import TASK=benchmarks/cli-textstats/task.yaml
case-import:
	@[ -n "$(TASK)" ] || { echo "❌ TASK is required. Example: TASK=benchmarks/cli-textstats/task.yaml"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	@uv run python scripts/import_case.py --task $(TASK)

# Import a SWE-bench Lite/Verified instance as a Case (fetches from HuggingFace).
# Usage: make swebench-import INSTANCE=pallets__flask-4992
swebench-import:
	@[ -n "$(INSTANCE)" ] || { echo "❌ INSTANCE is required. Example: INSTANCE=pallets__flask-4992"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/import_swebench.py --instance $(INSTANCE)

# Prove the SWE-bench provision+test harness with the golden patch (no tokens).
# Usage: make swebench-selftest INSTANCE=pallets__flask-4992
swebench-selftest:
	@[ -n "$(INSTANCE)" ] || { echo "❌ INSTANCE is required. Example: INSTANCE=pallets__flask-4992"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	uv run python scripts/swebench_common.py --selftest $(INSTANCE)

# Import a SWE-bench Pro instance as a Case (image-based hard cases; Python only).
# Usage: make swebench-pro-import INSTANCE=instance_ansible__ansible-<sha>-v<sha>
swebench-pro-import:
	@[ -n "$(INSTANCE)" ] || { echo "❌ INSTANCE is required. Example: INSTANCE=instance_ansible__ansible-<sha>-v<sha>"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/import_swebench_pro.py --instance $(INSTANCE)

# Prove the SWE-bench Pro lane (docker provision + containerized eval) with the
# golden patch — no tokens. Needs docker; amd64 images (emulated on Apple Silicon).
# Usage: make swebench-pro-selftest INSTANCE=instance_ansible__ansible-<sha>-v<sha>
swebench-pro-selftest:
	@[ -n "$(INSTANCE)" ] || { echo "❌ INSTANCE is required. Example: INSTANCE=instance_ansible__ansible-<sha>-v<sha>"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	uv run python scripts/swebench_pro_common.py --selftest $(INSTANCE)

# Langfuse observability (ADR/plan: docs/plans/2026-08-langfuse-observability.md).
# All three are no-ops unless LANGFUSE_ENABLED=true with both keys in .env.

# Verify host + credentials and print the resolved configuration.
langfuse-check:
	@if [ ! -d .venv ]; then make install; fi
	@uv run python scripts/export_langfuse_traces.py --check

# Export one run's session. Usage: make langfuse-export RUN=tetris-v1-K-061
# Add DRY=1 to build and print the payload without sending anything.
langfuse-export:
	@[ -n "$(RUN)" ] || { echo "❌ RUN is required. Example: RUN=tetris-v1-K-061"; exit 1; }
	@if [ ! -d .venv ]; then make install; fi
	@uv run python scripts/export_langfuse_traces.py --run $(RUN) $(if $(DRY),--dry-run,)

# Export every run on disk. Span ids are derived from the run id, so re-running
# updates existing sessions instead of duplicating them.
# Usage: make langfuse-backfill [LIMIT=20] [DRY=1]
langfuse-backfill:
	@if [ ! -d .venv ]; then make install; fi
	@uv run python scripts/export_langfuse_traces.py --all $(if $(LIMIT),--limit $(LIMIT),) $(if $(DRY),--dry-run,)

# Reset the application SQLite database and reseed the Tetris pilot case.
# Pass PURGE=1 to also remove on-disk run state (data/runs/*, workspace/*) so a
# re-created run id cannot collide with a stale workspace. PURGE is destructive.
#
# Refuses to run while the stack is up. This target rewrites the database from
# the HOST; the api and worker containers reach the same file across a bind
# mount, and SQLite's WAL index (-shm) does not stay coherent across that
# boundary. Resetting under a live stack leaves the two containers reading
# different files, and the failure is silent for hours: the API accepts new
# runs, the worker cannot find them, and they sit "pending" forever.
# FORCE=1 skips the check — only ever correct if the stack is genuinely down.
app-reset-db:
	@running=$$(docker compose ps --services --filter status=running 2>/dev/null \
		| grep -E '^(api|worker)$$' | tr '\n' ' '); \
	if [ -n "$$running" ] && [ -z "$(FORCE)" ]; then \
		echo "✋ Refusing to reset: the stack is running ($$running)."; \
		echo "   Resetting the database from the host while those containers"; \
		echo "   hold it open splits their view of it — the API keeps writing to"; \
		echo "   the old file while the worker reads the new one, and every run"; \
		echo "   you create afterwards stays 'pending' because the worker cannot"; \
		echo "   see it. Nothing errors; you find out hours later."; \
		echo ""; \
		echo "   Do this instead:"; \
		echo "     make app-down && make app-reset-db && make app-up"; \
		exit 1; \
	fi
	@echo "🧹 Resetting application database..."
	@if [ ! -d .venv ]; then make install; fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/reset_db.py $(if $(PURGE),--purge-disk,)

# Compact the application database: drop artifact index rows the indexer no
# longer writes (workspace/ trees, runs that were deleted) and VACUUM the file.
# Non-destructive to runs — the artifact index rebuilds from disk on demand.
# Pass DRY=1 to only report what would be removed.
app-db-compact:
	@if [ ! -d .venv ]; then make install; fi
	@set -a; [ -f .env ] && . ./.env; set +a; \
	uv run python scripts/db_maintenance.py $(if $(DRY),--dry-run,)

# Stop Docker container
stop-docker:
	@echo "🛑 Stopping Docker container..."
	@docker stop ${CONTAINER_NAME} 2>/dev/null || true
	@docker rm ${CONTAINER_NAME} 2>/dev/null || true
	@echo "✅ Container stopped!"

# =============================================================================
# USEFUL COMMANDS
# =============================================================================

# Read-only quality gate (CI-safe: never mutates the working tree).
# Mirrors `make fix`/`make format` checks without applying changes.
check:
	@echo "🔎 Running read-only quality gate..."
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && ruff format --check src/ tests/ scripts/
	@. $(VENV_DIR)/bin/activate && ruff check src/ tests/ scripts/
	@. $(VENV_DIR)/bin/activate && bandit -r src/ tests/ scripts/ -ll -q
	@. $(VENV_DIR)/bin/activate && mypy src/ scripts/
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src pytest tests/ -n auto --cov=src --cov-report=term-missing
	@$(MAKE) --no-print-directory check-skill-tests
	@echo "✅ Quality gate passed (read-only)."

# The skills' own tests (.github/skills*/*/tests, e.g. review_pr and
# address_review): standard-library unittest, outside pytest's testpaths. One
# discover per folder, so each runs as <skill>.tests and the skills' test
# packages never clash. The template runs the same for .github/skills/.
# -B: no __pycache__ under .github/skills*, which check-sync would see as drift.
check-skill-tests:
	@if [ ! -d .venv ]; then make install; fi
	@echo "🧪 Running the skills' own tests..."
	@for d in .github/skills/*/tests .github/skills-external/*/tests; do \
		[ -d "$$d" ] || continue; \
		$(VENV_DIR)/bin/python -B -m unittest discover -s "$$d" -t "$$(dirname "$$(dirname "$$d")")" -q || exit 1; \
	done
	@echo "✅ Skill tests passed."

# Read-only frontend gate: type check, then a production build.
#
# Separate from `make check` because it needs node, which the Python-only
# contributor path does not install. `make ci` runs both.
# The build matters as well as tsc: vite resolves imports and fails on a module
# tsc is happy to type-check but cannot bundle.
# FRONTEND_IN_DOCKER=1 keeps the full pre-push gate portable without host npm.
.PHONY: check-frontend check-frontend-host
check-frontend: $(if $(filter 1,$(FRONTEND_IN_DOCKER)),game-runtime-verify,check-frontend-host)

check-frontend-host:
	@echo "🔎 Running read-only frontend gate..."
	@if [ ! -d frontend/node_modules ]; then cd frontend && npm ci; fi
	@cd frontend && npm run typecheck
	@cd frontend && npm run test:racing
	@cd frontend && npm run test:healthtech
	@cd frontend && npm run test:game-runtime
	@cd frontend && npm run test:capture
	@cd frontend && npm run test:local
	@cd frontend && npm run test:cases
	@cd frontend && npm run test:share
	@cd frontend && npx vite build
	@echo "✅ Frontend gate passed (read-only)."

# Static type checking only.
typecheck:
	@if [ ! -d .venv ]; then make install; fi
	@. $(VENV_DIR)/bin/activate && mypy src/ scripts/

# Full CI pipeline: read-only quality gate + skill-sync drift gate.
# CI must verify, not mutate — use `make fix`/`make format` locally instead.
ci:
	@echo "🚀 Running full CI pipeline (read-only)..."
	@make check
	@make check-sync
	@make check-frontend
	@echo "✅ CI pipeline completed successfully!"

# =============================================================================
# TEMPLATE SYNC WORKFLOW
# =============================================================================

# Bootstrap a fresh clone of this template as a new project.
# Renames the package, rewrites references (keeping the upstream template URL),
# creates .env, then chains environment setup and the read-only gates.
# Usage:
#   make init NAME=my_project [LEVEL=minimal|full]
# LEVEL picks the skills the project starts with (ADR-0085; default minimal):
# it writes harness.toml, and `sync-skills` links and lists only those. The
# other skills stay in .github/skills*/, one harness.toml line away. PROFILE is the
# former name of LEVEL and still works.
# Preview without writing:
#   python3 scripts/init_project.py --name my_project --dry-run
init:
	@[ -n "$(NAME)" ] || { echo "❌ Usage: make init NAME=my_project"; exit 1; }
	@python3 scripts/init_project.py --name "$(NAME)" $(if $(or $(LEVEL),$(PROFILE)),--level "$(or $(LEVEL),$(PROFILE))",)
	@$(MAKE) install
	@$(MAKE) format
	@$(MAKE) sync-skills
	@$(MAKE) template-remote-setup
	@$(MAKE) ci
	@echo "✅ Project '$(NAME)' initialized. Review the diff and commit."

# Add (or update) template remote used for repository synchronization.
# Usage:
#   make template-remote-setup
#   make template-remote-setup TEMPLATE_REPO=git@github.com:org/your-template.git
template-remote-setup:
	@set -e; \
	echo "🔗 Configuring template remote '$${TEMPLATE_REMOTE:-$(TEMPLATE_REMOTE)}'..."; \
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then \
		echo "❌ This directory is not a git repository."; \
		exit 1; \
	fi; \
	if git remote get-url $(TEMPLATE_REMOTE) >/dev/null 2>&1; then \
		echo "ℹ️  Remote '$(TEMPLATE_REMOTE)' already exists. Updating URL..."; \
		git remote set-url $(TEMPLATE_REMOTE) $(TEMPLATE_REPO); \
	else \
		echo "➕ Adding remote '$(TEMPLATE_REMOTE)'..."; \
		git remote add $(TEMPLATE_REMOTE) $(TEMPLATE_REPO); \
	fi; \
	echo "✅ Template remote configured:"; \
	git remote -v | grep '^$(TEMPLATE_REMOTE)\s' || true

# Fetch template updates and show commit delta before merging/rebasing.
# Usage:
#   make template-sync-preview
template-sync-preview:
	@set -e; \
	echo "📥 Fetching updates from $(TEMPLATE_REMOTE)..."; \
	git fetch $(TEMPLATE_REMOTE); \
	echo "📊 Incoming commits from $(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH):"; \
	if git rev-list --count HEAD..$(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH) >/dev/null 2>&1; then \
		count="$$(git rev-list --count HEAD..$(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH))"; \
		echo "   $$count commit(s) ahead in template branch."; \
		git --no-pager log --oneline --decorate --graph HEAD..$(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH) | head -n 30 || true; \
	else \
		echo "⚠️  Could not compare branches. Verify remote/branch names."; \
	fi

# Merge template changes into current branch.
# Usage:
#   make template-sync-merge
#   make template-sync-merge TEMPLATE_BRANCH=develop
template-sync-merge:
	@set -e; \
	echo "🧭 Checking working tree status..."; \
	if [ -n "$$(git status --porcelain)" ]; then \
		echo "❌ Working tree is not clean. Commit or stash before syncing."; \
		exit 1; \
	fi; \
	git fetch $(TEMPLATE_REMOTE); \
	echo "🔀 Merging $(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH) into $$(git branch --show-current)..."; \
	git merge --no-ff $(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH) || { \
		echo "⚠️  Merge conflicts detected. Resolve them and continue with 'git commit'."; \
		echo "   Tip: git status && git diff --name-only --diff-filter=U"; \
		exit 1; \
	}; \
	echo "✅ Template merge completed."

# Rebase current branch on top of template changes.
# Usage:
#   make template-sync-rebase
template-sync-rebase:
	@set -e; \
	echo "🧭 Checking working tree status..."; \
	if [ -n "$$(git status --porcelain)" ]; then \
		echo "❌ Working tree is not clean. Commit or stash before syncing."; \
		exit 1; \
	fi; \
	git fetch $(TEMPLATE_REMOTE); \
	echo "🧬 Rebasing $$(git branch --show-current) onto $(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH)..."; \
	git rebase $(TEMPLATE_REMOTE)/$(TEMPLATE_BRANCH) || { \
		echo "⚠️  Rebase conflicts detected. Resolve and continue with 'git rebase --continue'."; \
		echo "   If needed: git rebase --abort"; \
		exit 1; \
	}; \
	echo "✅ Template rebase completed."

# Selective sync: pull ONLY the governance layer (skills, agents, governance docs,
# adapter templates) from the template at a tag/branch, then regenerate adapters.
# Unlike template-sync-merge/-rebase, this does NOT touch your code, Makefile, or data.
# Usage:
#   make template-sync                          # latest v* tag, all tools
#   make template-sync REF=v0.2.0 TOOL=opencode # pin a tag, one tool
#   make template-sync PREVIEW=1                # show incoming governance diff only
template-sync:
	@uv run python scripts/template_sync.py \
		$(if $(REF),--ref $(REF),) \
		$(if $(TOOL),--tool $(TOOL),) \
		$(if $(REMOTE),--remote $(REMOTE),) \
		$(if $(BRANCH),--branch $(BRANCH),) \
		$(if $(PREVIEW),--preview,)

# Cut a template release: bump pyproject version, require a CHANGELOG entry, and
# create an annotated semver tag. Template-side only. Push manually afterwards.
# Usage: make template-release VERSION=0.2.0
template-release:
	@[ -n "$(VERSION)" ] || { echo "❌ VERSION is required. Example: VERSION=0.2.0"; exit 1; }
	@set -e; \
	if [ -n "$$(git status --porcelain)" ]; then \
		echo "❌ Working tree is not clean. Commit or stash before releasing."; exit 1; \
	fi; \
	grep -q "^## \[$(VERSION)\]" CHANGELOG.md || { \
		echo "❌ CHANGELOG.md has no '## [$(VERSION)]' section. Add it first."; exit 1; \
	}; \
	uv run python -c "import re,pathlib; p=pathlib.Path('pyproject.toml'); t=p.read_text(); p.write_text(re.sub(r'^version = \".*\"', 'version = \"$(VERSION)\"', t, count=1, flags=re.M))"; \
	git add pyproject.toml CHANGELOG.md; \
	git commit -m "release: v$(VERSION)"; \
	git tag -a "v$(VERSION)" -m "Template release v$(VERSION)"; \
	echo "✅ Tagged v$(VERSION). Push with: git push origin $$(git branch --show-current) --tags"

# =============================================================================
# AI TOOL SKILLS SYNC
# Declarative engine: src/ml_python_base/skills_sync, driven by
# adapters/registry.toml. Add a new AI tool by adding ONE [[tool]] entry to
# the registry (plus a template under adapters/templates/) -- no Makefile edit.
# =============================================================================

# Materialize Claude Code native skills (.claude/skills symlinks).
setup-claude-skills:
	@$(SKILLS_SYNC) link --tool claude

# Materialize OpenCode native skills (.opencode/skills).
# No-op: opencode already loads .claude/skills/ which is identical. Generating a
# second copy causes duplicate-skill warnings in every opencode run. If opencode
# ever supports per-tool skill paths and this needs to be separated, re-enable.
setup-opencode-skills:
	@echo "  setup-opencode-skills: skipped (opencode uses .claude/skills/ — no duplicate needed)"

# Materialize Antigravity native skills (.agents/skills copies + manifest).
setup-antigravity-skills:
	@$(SKILLS_SYNC) link --tool antigravity

# Project governed agents (.github/agents) into each tool's native agent format.
sync-agents:
	@$(SKILLS_SYNC) agents

# Regenerate the managed skill region inside every adapter file.
render-adapters:
	@$(SKILLS_SYNC) render

# Ingest ad-hoc external skills, refresh skills-lock.json, and rebuild every
# native adapter view (Claude / OpenCode / Antigravity) + adapter skill regions.
sync-skills:
	@$(SKILLS_SYNC) sync

# Fail if any generated skill artifact is stale (CI drift gate).
check-sync:
	@$(SKILLS_SYNC) check

# Harness levels (ADR-0085, ADR-0126): list them and what this repo carries, or select
# one (writes harness.toml and rebuilds the views). `skill-profile` is the Lab's former
# name for the same target. Usage: make skill-level [SET=minimal]
skill-level skill-profile:
	@$(SKILLS_SYNC) level $(if $(SET),--set $(SET),)

# Lab: a profile x model grid (harness_by_model). Usage:
# make skill-profile-experiment MODELS="claude-haiku-4-5-20251001 claude-opus-5-5" CASES="a b c" [PROFILES="full minimal" REPS=3 LAUNCH=1]
skill-profile-experiment:
	@[ -n "$(MODELS)" ] || { echo "❌ MODELS is required (two or more)."; exit 1; }
	@[ -n "$(CASES)" ] || { echo "❌ CASES is required (3+ cases for a verdict)."; exit 1; }
	@$(LAB_PY) scripts/profile_experiment.py --models $(MODELS) --cases $(CASES) $(if $(PROFILES),--profiles $(PROFILES),) --reps $(or $(REPS),3) --harness $(or $(HARNESS),claude) $(if $(LAUNCH),--launch,)

# Lab: A/B a rewritten skill (staged under its own name) against the governed one.
# Usage: make refine-skill SKILL=verify_changes CANDIDATE=verify_changes-v2 MODEL=... CASES="a b c" [PROFILE=minimal INVOKE=1 REPS=3 LAUNCH=1]
refine-skill:
	@[ -n "$(SKILL)" ] && [ -n "$(CANDIDATE)" ] || { echo "❌ SKILL and CANDIDATE are required."; exit 1; }
	@[ -n "$(MODEL)" ] || { echo "❌ MODEL is required."; exit 1; }
	@[ -n "$(CASES)" ] || { echo "❌ CASES is required (3+ cases for a verdict)."; exit 1; }
	@$(LAB_PY) scripts/refine_skill.py --skill $(SKILL) --candidate $(CANDIDATE) --model $(MODEL) --cases $(CASES) $(if $(PROFILE),--profile $(PROFILE),) $(if $(INVOKE),--invoke,) --reps $(or $(REPS),3) --harness $(or $(HARNESS),claude) $(if $(LAUNCH),--launch,)

# Lab: trial one governed skill on top of a profile, asked for (ADR-0089).
# Usage: make add-skill-trial SKILL=sensible_testing MODEL=... CASES="a b c" [PROFILE=minimal REPS=3 LAUNCH=1]
add-skill-trial:
	@[ -n "$(SKILL)" ] || { echo "❌ SKILL is required."; exit 1; }
	@[ -n "$(MODEL)" ] || { echo "❌ MODEL is required."; exit 1; }
	@[ -n "$(CASES)" ] || { echo "❌ CASES is required (target cases plus one general case)."; exit 1; }
	@$(LAB_PY) scripts/add_skill_trial.py --skill $(SKILL) --model $(MODEL) --cases $(CASES) $(if $(PROFILE),--profile $(PROFILE),) --reps $(or $(REPS),3) --harness $(or $(HARNESS),claude) $(if $(LAUNCH),--launch,)

# Lab: stage a case's candidate skill (benchmarks/<case>/candidate-skill/<name>/) so an
# "Add skills" experiment can trial it (ADR-0087). Usage: make stage-candidate SKILL=review_pull_request [REPLACE=1]
# Without SKILL it lists the candidates.
stage-candidate:
	@$(LAB_PY) scripts/stage_candidate_skill.py $(if $(SKILL),--skill $(SKILL),--list) $(if $(REPLACE),--replace,)

# Regenerate each case's `harness` prompt from its `default` sibling (ADR-0047).
prompts:
	@. $(VENV_DIR)/bin/activate && python scripts/build_prompt_variants.py

# Fail if any `harness` prompt drifted from its `default` sibling (CI drift gate).
prompts-check:
	@. $(VENV_DIR)/bin/activate && python scripts/build_prompt_variants.py --check

# Regenerate each healthtech case's `starter/` from its hidden `grader/persona.json`.
healthtech-personas:
	@. $(VENV_DIR)/bin/activate && python benchmarks/_healthtech/build_personas.py

# Fail if any healthtech `starter/` file drifted from its persona (CI drift gate).
healthtech-personas-check:
	@. $(VENV_DIR)/bin/activate && python benchmarks/_healthtech/build_personas.py --check

# Download the HealthBench consensus file, verify its sha256 and extract
# healthbench-consensus-v1's prompts and rubrics into git-ignored paths.
healthbench-fetch:
	@. $(VENV_DIR)/bin/activate && python scripts/healthbench_fetch.py

# A built agent plays an intake persona over HTTP and the lab grades it
# (docs/healthtech-cases.md, "A built agent plays"). BASE_URL is required and
# has no default: nothing here targets a deployed service on its own.
# Example: make healthtech-agent-episode CASE=intake-play-t2 AGENT=intake BASE_URL=http://localhost:8000 INTAKE_ID=<flow>
# Optional: TOKEN (demo-user bearer), ROUTER_MODEL, MAX_TURNS, OUT, and for
# AGENT=r4d: R4D_MODEL, LANGUAGE (read from the make command line only, since
# LANGUAGE is also a gettext environment variable on many shells).
.PHONY: healthtech-agent-episode
healthtech-agent-episode:
	@[ -n "$(BASE_URL)" ] || { echo "❌ BASE_URL is required (e.g. http://localhost:8000); there is no default."; exit 1; }
	@[ -n "$(CASE)" ] || { echo "❌ CASE is required (intake-play-t1, -t2 or -t3)."; exit 1; }
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src python scripts/healthtech_agent_episode.py \
		--case "$(CASE)" --agent "$(if $(AGENT),$(AGENT),intake)" --base-url "$(BASE_URL)" \
		$(if $(INTAKE_ID),--intake-id "$(INTAKE_ID)",) \
		$(if $(TOKEN),--token "$(TOKEN)",) \
		$(if $(ROUTER_MODEL),--router-model "$(ROUTER_MODEL)",) \
		$(if $(R4D_MODEL),--r4d-model "$(R4D_MODEL)",) \
		$(if $(filter command line,$(origin LANGUAGE)),--language "$(LANGUAGE)",) \
		$(if $(MAX_TURNS),--max-turns "$(MAX_TURNS)",) \
		$(if $(OUT),--out "$(OUT)",)

# Remove all external skills and reset native views to internal-only.
purge-external-skills:
	@$(SKILLS_SYNC) purge

# Show help information about available commands
help:
	@echo "🧰 Agentic Harness Lab - Available Commands:"
	@echo ""
	@echo "Development Setup:"
	@echo "  make init NAME=my_project Bootstrap a fresh clone as a new project (rename + env + gates; LEVEL=minimal)"
	@echo "  make install              Set up virtual environment and dependencies"
	@echo "  make auth-codex           Sign Codex CLI in with your ChatGPT plan (lab session, not ~/.codex)"
	@echo "  make auth-gemini          Sign Gemini CLI in with Google (lab session, not ~/.gemini)"
	@echo "  make auth-status          Show whether the codex/gemini subscription sessions exist"
	@echo "  make setup-hooks          Set up pre-commit hooks"
	@echo "  make generate-requirements Generate requirements.txt from current environment"
	@echo ""
	@echo "Code Quality:"
	@echo "  make format               Automatically format code (ruff format + imports)"
	@echo "  make lint                 Full quality analysis (ruff + bandit)"
	@echo "  make lint-fast            Fast analysis with ruff only"
	@echo "  make fix                  Automatically fix issues (ruff check + format)"
	@echo "  make check                Read-only quality gate (CI-safe: format+lint+bandit+mypy+tests)"
	@echo "  make typecheck            Static type checking with mypy"
	@echo "  make ci                   Full read-only pipeline: check + check-sync + check-frontend"
	@echo ""
	@echo "Testing:"
	@echo "  make test                 Run all tests with coverage"
	@echo "  make test-unit            Run unit tests only"
	@echo "  make test-integration     Run marked integration tests"
	@echo ""
	@echo "Application Execution (Local):"
	@echo "  make app-up              Start the local web app (api + celery worker + redis + frontend)"
	@echo "  make app-down            Stop the local web app (required before make app-reset-db)"
	@echo "  make app-up-prod         Start the always-on stack (nginx :8080, API not on the LAN)"
	@echo "  make app-down-prod       Stop the always-on stack"
	@echo "  make app-reset-db        Wipe the database and reseed (stack must be down)"
	@echo "  make backup              Snapshot .env, the database and run artifacts"
	@echo "  make app-smoke-test      Verify Docker stack health and run lifecycle"
	@echo "  make app-runner-smoke    Run one benchmark inside the runner container (RUN=...)"
	@echo "  make app-test            Build the frontend app"
	@echo "  make set-password        Protect the web UI with an admin password (OFF=1 to disable)"
	@echo ""
	@echo "OpenCode (self-hosted / cloud, via .env):"
	@echo "  make opencode            Launch opencode TUI with .env loaded"
	@echo "  make opencode-doctor     Check opencode install + local endpoints"
	@echo ""
	@echo "Docker:"
	@echo "  make build-api           Build API Docker image"
	@echo "  make build-fresh         Build without cache"
	@echo "  make run-api-docker      Run API in Docker container"
	@echo "  make stop-docker         Stop Docker container"
	@echo ""
	@echo "Service URLs:"
	@echo "  🚀 FastAPI: http://localhost:8009"
	@echo "  📖 API Documentation: http://localhost:8009/docs"
	@echo ""
	@echo "Utilities:"
	@echo "  make help                Show this help message"
	@echo "  make template-remote-setup Add/update template upstream remote"
	@echo "  make template-sync-preview Fetch template and preview incoming commits"
	@echo "  make template-sync-merge Merge template branch into current branch"
	@echo "  make template-sync-rebase Rebase current branch onto template branch"
	@echo "  make setup-claude-skills Generate .claude/skills native symlinks from governed skills"
	@echo "  make setup-antigravity-skills Generate .agents/skills native mirror from governed skills"
	@echo "  make setup-opencode-skills No-op (opencode reads .claude/skills/)"
	@echo "  make render-adapters     Regenerate the managed skill region in every adapter file"
	@echo "  make sync-skills         Sync external skills to .github/skills-external and refresh native adapters"
	@echo "  make check-sync          Fail if generated skill artifacts are stale (CI drift gate)"
	@echo "  make skill-level [SET=]   List harness levels / select one into harness.toml (ADR-0085)"
	@echo "  make skill-census        Skill usage per model/case/harness, with each skill's size"
	@echo "  make skill-profile-experiment / refine-skill   Lab experiments on profiles and rewrites"
	@echo "  make add-skill-trial SKILL=<name>   Trial one skill on top of a profile (default minimal)"
	@echo "  make stage-candidate SKILL=<name>   Stage a case's candidate skill for a trial (lists them without SKILL)"
	@echo "  make purge-external-skills Purge all external skills and reset metadata"
	@echo "  make langfuse-check      Verify the Langfuse host and credentials"
	@echo "  make langfuse-export     Export one run's traces (RUN=... [DRY=1])"
	@echo "  make langfuse-backfill   Export every run on disk ([LIMIT=N] [DRY=1])"
	@echo "  make clean               Clean cache and generated files"
	@echo ""

# Clean generated files and cache
clean:
	@echo "🧹 Cleaning..."
	@rm -rf __pycache__ .pytest_cache htmlcov .coverage .mypy_cache .ruff_cache
	@rm -f security-report.json
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@echo "✅ Cleanup completed!"

# Set help as default goal
.DEFAULT_GOAL := help

# Declare phony targets
.PHONY: auth-codex auth-gemini auth-status init install setup-hooks opencode opencode-doctor build-api run-api-docker stop-docker build-fresh app-up app-down app-up-prod app-down-prod app-reset-db backup app-smoke-test app-runner-smoke app-test images-3d sandbox-build clean help generate-requirements test test-unit format lint lint-fast fix fix-force check check-skill-tests typecheck ci template-remote-setup template-sync-preview template-sync-merge template-sync-rebase setup-claude-skills setup-antigravity-skills setup-opencode-skills sync-agents render-adapters sync-skills check-sync prompts prompts-check healthtech-personas healthtech-personas-check healthbench-fetch purge-external-skills sync-gateway-models set-password demo-check harness-check harness-export case-import app-worker-host app-api-host app-host improve harness-proposal harness-reproduce harness-proposal-issue harness-proposal-outcome harness-status harness-sync-preview harness-sync-branch harness-sync-clean langfuse-check langfuse-export langfuse-backfill prune skill-census skill-level skill-profile skill-profile-experiment refine-skill add-skill-trial stage-candidate

# Text gameplay contract fixture (PR1); this does not run a coding benchmark.
# MODEL is optional and must identify an already loaded LM Studio model.
.PHONY: gameplay-episode gameplay-verify
gameplay-episode:
	@[ -n "$(EPISODE)" ] || { echo "EPISODE is required (use a new id for each recording)."; exit 1; }
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src python scripts/gameplay_episode.py --episode-id "$(EPISODE)" $(if $(MODEL),--model "$(MODEL)",) $(if $(BASE_URL),--base-url "$(BASE_URL)",) $(if $(SEED),--seed "$(SEED)",)

gameplay-verify:
	@[ -n "$(REPLAY)" ] || { echo "REPLAY is required."; exit 1; }
	@. $(VENV_DIR)/bin/activate && PYTHONPATH=${PWD}/src python scripts/gameplay_episode.py --verify "$(REPLAY)"

# Purpose-built fixed-game runtime: no host Node/npm or game-engine installation.
.PHONY: game-runtime-build game-runtime-up game-runtime-check
game-runtime-build:
	@docker compose build game-runtime

game-runtime-up:
	@docker compose up -d game-runtime

game-runtime-check:
	@docker compose run --rm --no-deps game-runtime node game-runtime/cli.mjs calibrate

# Build-stage verification uses locked tools inside Docker, not host npm.
.PHONY: game-runtime-verify
game-runtime-verify:
	@docker build --target verify -f Dockerfile.game-runtime .

.PHONY: vision-up vision-down
vision-up:
	@docker compose --profile vision build capture
	@docker compose --profile vision up -d --wait capture

vision-down:
	@docker compose --profile vision stop capture
