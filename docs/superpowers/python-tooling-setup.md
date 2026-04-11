# Python Project Tooling Setup Guide

A step-by-step guide to wire up the full local + CI quality pipeline for a Python project: **uv** for deps, **ruff** for lint/format, **mypy** for types, **pytest** for tests, **pre-commit** for local hooks, and **GitHub Actions** for CI.

Audience: an AI agent setting up a fresh Python repo (or retrofitting an existing one). Python 3.13+ assumed; adjust version numbers if targeting something older.

---

## Overview: how the pieces fit

| Layer | Tool | Runs where |
|---|---|---|
| Dependency management | `uv` | Local + CI |
| Lint | `ruff check` | Local + pre-commit + CI |
| Format | `ruff format` | Local + pre-commit + CI |
| Type check | `mypy` | Local + CI (NOT in pre-commit) |
| Test | `pytest` | Local + CI (NOT in pre-commit) |
| Commit-time enforcement | `pre-commit` (local git hook) | Local |
| PR-time enforcement | GitHub Actions | CI |

**Rule of thumb:** pre-commit catches fast, file-local issues on `git commit`. CI catches everything, including slow things (mypy, pytest). Pre-commit does not replace CI — it just shortens the feedback loop for the quick checks.

---

## Step 1 — Install uv

[uv](https://docs.astral.sh/uv/) is the dependency manager. It replaces `pip`, `pip-tools`, `poetry`, and `virtualenv` in a single tool.

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows (PowerShell)
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Verify: `uv --version`.

---

## Step 2 — Create `pyproject.toml`

All tool config lives in this one file. Create it at the repo root:

```toml
[project]
name = "your-project-name"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
    # Runtime dependencies
    "your-runtime-dep",

    # Dev / CI tools — listed alongside runtime deps for simplicity.
    # If your project is a library published to PyPI, move these to
    # [dependency-groups] dev = [...] instead to keep them out of the
    # installed package.
    "pytest",
    "mypy",
    "ruff",
    "pre-commit",
]
```

Then run:

```bash
uv sync
```

This creates `.venv/` and `uv.lock`. **Commit `pyproject.toml` and `uv.lock`.** Add `.venv/` to `.gitignore`.

---

## Step 3 — Configure ruff (lint + format)

Add to `pyproject.toml`:

```toml
[tool.ruff]
target-version = "py313"
line-length = 88

[tool.ruff.lint]
select = [
    "E",    # pycodestyle errors
    "W",    # pycodestyle warnings
    "F",    # pyflakes (unused imports, undefined names)
    "I",    # isort (import sorting)
    "UP",   # pyupgrade (modernize Python syntax)
    "B",    # flake8-bugbear (common bug patterns)
    "SIM",  # flake8-simplify (code simplification)
    "T20",  # flake8-print (no stray print statements)
]
ignore = [
    "E501",  # line too long — the formatter already handles this
]

[tool.ruff.lint.isort]
known-first-party = ["your_package_name"]
```

**Rule selection rationale:** `E`/`W`/`F`/`I` are the bare minimum everyone uses. `UP` modernizes syntax automatically as you bump Python versions. `B` catches common bugs (mutable default args, etc.). `SIM` nudges toward idiomatic code. `T20` blocks stray debug prints. Everything else is optional and situational — add more rules later as the project matures.

**Commands:**
```bash
uv run ruff check .            # lint
uv run ruff check --fix .      # lint + auto-fix
uv run ruff format .           # format
uv run ruff format --check .   # format check (CI mode)
```

---

## Step 4 — Configure mypy (type check)

Add to `pyproject.toml`:

```toml
[tool.mypy]
python_version = "3.13"
warn_return_any = true
warn_unused_configs = true
check_untyped_defs = true
# Start permissive so mypy doesn't drown the project in errors on day one.
# Tighten this as annotation coverage grows.
disallow_untyped_defs = false

# Suppress missing-stub errors from third-party libs that don't ship
# type stubs. Add one of these per misbehaving library.
[[tool.mypy.overrides]]
module = "some_untyped_library.*"
ignore_missing_imports = true
```

**Philosophy:** start loose. A strict mypy config on an untyped codebase produces thousands of errors and discourages the team from fixing any of them. Begin with `disallow_untyped_defs = false` + `check_untyped_defs = true` — this catches real bugs in typed code without demanding annotations everywhere. Tighten later.

**Commands:**
```bash
uv run mypy your_package/
```

---

## Step 5 — Configure pytest

Add to `pyproject.toml`:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
```

Create the test directory:
```
tests/
  __init__.py
  test_something.py
```

**Commands:**
```bash
uv run pytest -v
```

---

## Step 6 — Create `.pre-commit-config.yaml`

Create `.pre-commit-config.yaml` at repo root:

```yaml
repos:
  # Ruff as a LOCAL hook using uv run — this keeps pre-commit in lockstep
  # with the ruff version in uv.lock, so you never have pre-commit format
  # a file one way while CI disagrees.
  - repo: local
    hooks:
      - id: ruff
        name: ruff (lint)
        entry: uv run ruff check --fix
        language: system
        types: [python]
        require_serial: true
      - id: ruff-format
        name: ruff (format)
        entry: uv run ruff format
        language: system
        types: [python]
        require_serial: true

  # Hygiene hooks from the pre-commit project (no version drift concerns).
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v6.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-json
      - id: check-yaml
      - id: check-toml
      - id: check-merge-conflict
```

### Install the git hook

Each contributor runs this once after cloning:

```bash
uv run pre-commit install
```

This writes a shim into `.git/hooks/pre-commit` that invokes the framework on every `git commit`.

### Verify

Run all hooks against every file manually:

```bash
uv run pre-commit run --all-files
```

The first run will likely fix some files (trailing whitespace, missing final newlines). Re-stage and re-run until clean.

### Why ruff is a LOCAL hook, not `astral-sh/ruff-pre-commit`

The official `astral-sh/ruff-pre-commit` repo is the most common approach, but it **bundles its own ruff binary** pinned to the `rev:` in the config. If that version drifts from the ruff installed by `uv sync` (which comes from `uv.lock`), you get the deeply annoying case where:

1. Local pre-commit formats a file one way.
2. You push.
3. CI runs `uv run ruff format --check` with a different ruff version.
4. CI fails because it would format differently.
5. You're stuck with a version mismatch.

The local hook calls `uv run ruff` directly, so it uses whatever ruff the project has pinned in `uv.lock`. Same tool, same version, everywhere.

**Cost:** each hook invocation goes through uv, which adds ~200ms overhead. Negligible for interactive commits.

### Why mypy and pytest are NOT in pre-commit

- **mypy** needs full project context to resolve types correctly. Running it on only the staged files gives false positives (missing imports, etc.). You'd need `pass_filenames: false` and full-project mode, which takes 10–30s per commit — too slow. Leave mypy in CI.
- **pytest** is similar: running on changed tests only is misleading (a change in `foo.py` can break `test_bar.py`). A full test run on every commit is too slow. Leave pytest in CI.

Pre-commit's sweet spot is fast, file-local, fix-in-place checks. Anything else belongs in CI.

---

## Step 7 — GitHub Actions CI

Create `.github/workflows/ci.yaml`:

```yaml
name: CI

on:
  pull_request:
    branches: [main]

jobs:
  lint-and-typecheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: astral-sh/setup-uv@v6

      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"

      - name: Install dependencies
        run: uv sync

      - name: Ruff lint
        run: uv run ruff check .

      - name: Ruff format check
        run: uv run ruff format --check .

      - name: Mypy
        run: uv run mypy your_package/

      - name: Pytest
        run: uv run pytest -v
```

### Why only `pull_request` and not `push`

`pull_request` is the gate. PRs cannot merge until these checks pass (if you enable branch protection — see below). Adding `push: branches: [main]` is redundant: by the time a push-triggered job runs, the code has already landed. The push job can't block anything, it can only tell you something is broken after the fact. Two cases where push-to-main is worth adding back:

1. **You push directly to main** (solo repo, no PR flow). Then push is the only chance to run CI.
2. **You want a green/red status badge** in the README reflecting main's current health.

Otherwise, skip it.

### Branch protection (optional but recommended)

In GitHub repo settings → Branches → Branch protection rules → Add rule for `main`:

- **Require a pull request before merging**
- **Require status checks to pass before merging** — select the `lint-and-typecheck` check
- **Require branches to be up to date before merging**

This turns the CI job into an actual merge gate.

---

## Step 8 — Verification

After completing all steps, run this full sequence to prove everything works:

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy your_package/
uv run pytest -v
uv run pre-commit run --all-files
```

All six must pass. If any fail, fix them before committing the tooling changes.

Then test the hook end-to-end:
```bash
uv run pre-commit install
echo "x   " > /tmp/test.py   # trailing whitespace
git add /tmp/test.py
git commit -m "test hook"    # should be blocked/fixed by trailing-whitespace hook
```

---

## Common gotchas

1. **Pre-commit hooks fire per-clone.** `pre-commit install` writes to `.git/hooks/`, which isn't tracked. Every contributor has to run it. Put it in your contributing docs or a `make setup` target.

2. **Hook modifies files → commit blocked.** If a hook like `ruff --fix` or `end-of-file-fixer` modifies a file, pre-commit aborts the commit because the staged content no longer matches the working tree. Re-stage (`git add`) and re-commit. This is annoying once, fast in steady state.

3. **`git commit --no-verify` bypasses all hooks.** Do not do this routinely. It's an escape hatch for true emergencies, not a workflow.

4. **Mypy output mentions an "unused section" warning.** This usually means a `[[tool.mypy.overrides]]` block references a module that no longer exists in the project. Delete the stale override.

5. **Ruff import sorting fights with a manual ordering you prefer.** Add the module to `known-first-party`, `known-third-party`, or use `# noqa: I001` on a specific import block. Rarely needed.

6. **On Windows, LF/CRLF warnings during commits.** Git is rewriting line endings because `core.autocrlf` is set. This is cosmetic. If you want consistent LF everywhere, add a `.gitattributes` file with `* text=auto eol=lf`.

7. **`uv sync` fails with "Failed to install: ... not found in registry".** Your `pyproject.toml` has a dependency with a typo or a version that doesn't exist. Fix the name/version.

8. **CI passes locally but fails on GitHub.** Usually one of:
   - Different Python version (pin `python-version` explicitly in `actions/setup-python`).
   - Different ruff version because you used the official ruff-pre-commit instead of the local hook. (See Step 6 for the fix.)
   - Tests that depend on local environment (files, env vars, OS-specific paths).

---

## Copy-pasteable file list

By the end, your repo should contain:

```
pyproject.toml             # Project metadata + ruff/mypy/pytest config
uv.lock                    # Pinned lockfile (commit this)
.pre-commit-config.yaml    # Pre-commit hook definitions
.github/workflows/ci.yaml  # CI workflow
.gitignore                 # At minimum: .venv/, __pycache__/, .mypy_cache/, .ruff_cache/, .pytest_cache/
your_package/              # Your source code
tests/                     # Your pytest tests
```

Everything should be in place and all six verification commands from Step 8 should pass before declaring the setup complete.
