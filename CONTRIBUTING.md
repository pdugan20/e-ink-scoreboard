# Contributing

## Development Setup

### 1. Install Dependencies

**Python dependencies:**

```bash
pip install -r requirements-dev.txt -r requirements-test.txt
bash scripts/install-browser.sh
```

Both the development and Pi installs include `requirements-runtime.txt`.
Change the browser version in `requirements-browser.txt`. Keep the full
hitherdither revision in the shared runtime file.

For runtime changes, run `bash scripts/update-pi-constraints.sh` with
[uv](https://docs.astral.sh/uv/pip/compile/) and commit the generated
`requirements-pi-constraints.txt`. The Pi install uses these pins on
64-bit Bookworm with Python 3.11 and Trixie with Python 3.13. Run
`pytest tests/unit/test_runtime_dependencies.py` to check both sets
and exercise the display palette without connecting a panel.

**JavaScript dependencies:**

```bash
npm install
```

### 2. Install Pre-commit Hooks

Pre-commit hooks automatically format and lint your code before each commit:

```bash
pre-commit install
```

This will run automatically on every commit. To run manually on all files:

```bash
pre-commit run --all-files
```

## Code Quality Standards

### General Rules

- **No emojis** in code, scripts, or documentation
- Use plain text alternatives: `[SUCCESS]`, `[ERROR]`, `[WARN]`, `[INFO]`
- Exception: README badges (shield.io images) are allowed
- Keep output clean and terminal-friendly

### Python

- **Formatter:** Ruff (line length: 88)
- **Linter:** Ruff
- **Configuration:** `pyproject.toml`

Run manually:

```bash
ruff format .
ruff check --fix .
```

### JavaScript

- **Formatter:** Oxfmt
- **Linter:** Oxlint
- **Configuration:** `.oxfmtrc.json`, `.oxlintrc.json`

Run manually:

```bash
npm run format
npm run lint:fix
```

### Logging

For log message conventions, see
**[docs/LOGGING_STYLE_GUIDE.md](docs/LOGGING_STYLE_GUIDE.md)**.

### Markdown

- **Linter:** markdownlint
- **Configuration:** `.markdownlint.json`

Run manually:

```bash
markdownlint '**/*.md' --ignore node_modules --ignore venv --fix
```

## Pre-commit Hooks

The following checks run automatically on commit:

- Trailing whitespace removal
- End-of-file fixing
- YAML/JSON validation
- Large file detection
- Merge conflict detection
- Ruff formatting (Python)
- Ruff linting (Python)
- Oxfmt formatting (JS/JSON/YAML/Markdown)
- Oxlint (JavaScript)
- markdownlint (Markdown)

## Testing

All code changes should include tests. See **[docs/TESTING.md](docs/TESTING.md)** for the complete testing guide.

**Quick commands:**

```bash
make test           # Run all tests (Python + JavaScript)
make test-coverage  # Run with coverage reports
make test-python    # Run Python tests only
make test-js        # Run JavaScript tests only
make test-browser   # Run Chromium tests against a local fixture server
```

With the development environment active, run `bash scripts/install-browser.sh`
before `make test-browser`. The integration job runs these tests on every PR
and main push. Files in `tests/browser/` use the `*_browser.py` suffix so the
regular Python suite can run without installing Chromium.

The settings page serves [HTMX](https://htmx.org/docs/#installing) locally.
The script in `src/static/vendor/` is the unmodified `dist/htmx.min.js` from
[`htmx.org@2.0.4`](https://www.npmjs.com/package/htmx.org/v/2.0.4), with
its license alongside it. When updating, change the versioned filename,
the integrity hash in `settings.html`, and the two exact file paths in the
formatter and end-of-file hook. Run `make test-browser` to verify that
status still updates without internet access.

**Test requirements:**

- All tests must pass before PR approval
- Maintain or improve code coverage
- Follow AAA pattern (Arrange-Act-Assert)
- Use descriptive test names
- Mock external dependencies

## CI Checks

All PRs must pass GitHub Actions CI checks:

- **Tests**: Python 3.11 through 3.13, JavaScript on Node 26, and Chromium integration
- **Python**: Ruff format --check, Ruff check
- **JavaScript**: Oxfmt --check, Oxlint
- **Markdown**: markdownlint

## Quick Reference

```bash
# Install everything
pip install -r requirements-dev.txt
npm install
pre-commit install

# Run all checks manually
pre-commit run --all-files

# Run specific tool
ruff format .
ruff check .
npm run lint && npm run format:check
```
