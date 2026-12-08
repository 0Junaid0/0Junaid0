# Setup & Maintenance Guide — `0Junaid0` GitHub Profile Dashboard

This repository powers the GitHub Profile Dashboard for **`@0Junaid0`** (`https://github.com/0Junaid0`) using GitHub-native Markdown, HTML, lightweight SVG dividers, a zero-dependency Python 3 updater, and GitHub Actions.

---

## 1. Repository Structure

```text
0Junaid0/
├── README.md                          # Main GitHub Profile Dashboard
├── SETUP.md                           # This guide
├── assets/
│   └── profile/
│       └── divider.svg                # Static purple-accent SVG divider
├── scripts/
│   └── update_readme.py               # GitHub REST API repository updater
├── tests/
│   └── test_update_readme.py          # Automated unit test suite (10 scenarios)
└── .github/
    └── workflows/
        └── update-profile.yml         # Scheduled (30 min) + manual workflow
```

---

## 2. How the Profile Dashboard Works

- **Manually curated sections** (Hero, About Me, Technology Stack, Featured Projects, GitHub Statistics, Contribution Graph, Currently Building, Contact) live directly in `README.md` outside the automation markers and are **never overwritten** by automation.
- **Auto-updated section** lives strictly between:
  ```markdown
  <!-- AUTO-REPOSITORIES:START -->
  <!-- AUTO-REPOSITORIES:END -->
  ```
- Every time `scripts/update_readme.py` runs, it fetches all public repositories for `0Junaid0` via the GitHub REST API (following pagination links), filters/sorts them, and regenerates the table between those two markers.
- When you create, rename, update, or delete a public repository, the next scheduled or manual workflow run reflects the change automatically without leaving stale entries behind.

---

## 3. Publishing to Your `0Junaid0/0Junaid0` Repository

1. Clone your profile repository (or copy these files into your local clone of `https://github.com/0Junaid0/0Junaid0`):
   ```bash
   git clone https://github.com/0Junaid0/0Junaid0.git
   ```
2. Copy `README.md`, `SETUP.md`, `assets/`, `scripts/`, `tests/`, and `.github/` into the root of that repository.
3. Review `git status` and `git diff`, then commit and push to `main`:
   ```bash
   git add README.md SETUP.md assets scripts tests .github
   git commit -m "feat(profile): redesign GitHub profile dashboard with auto repo sync"
   git push origin main
   ```
4. Verify GitHub Actions write permissions:
   - Go to **Repository Settings → Actions → General → Workflow permissions**.
   - Confirm **Read and write permissions** is allowed (the workflow also declares `permissions: contents: write` explicitly).

---

## 4. Customizing Your Profile

- **Update Hero / Bio / Links / Currently Building:** Edit those sections directly in `README.md`.
- **Add or Remove Featured Projects:** Edit the `<table>` inside the `## Featured Projects` section of `README.md`. Featured projects are intentionally curated manually so your best work stays pinned at the top.
- **Exclude Specific Repositories from Auto-Update:**
  - Edit `DEFAULT_EXCLUDED_REPOS` in `scripts/update_readme.py`, **or** pass `--exclude repo1 repo2` in `.github/workflows/update-profile.yml`.
- **Change Max Displayed Repositories or Sort Order:**
  - Update `--max-repos` (default: `8`) or `--sort-by` (`pushed_at`, `updated_at`, `stars`) in `scripts/update_readme.py` or the workflow `run:` command.

---

## 5. Running Locally

Requires **Python 3.10+** (no third-party `pip` packages needed).

```bash
# Preview without writing to README.md
python scripts/update_readme.py --dry-run

# Update README.md live from GitHub API
python scripts/update_readme.py

# Run the automated unit test suite
python -m unittest discover -s tests -v
```

*(Tip: To avoid GitHub's 60 requests/hour unauthenticated rate limit during local testing, you can optionally export `GITHUB_TOKEN` in your shell—never commit tokens into source files.)*

---

## 6. Triggering GitHub Actions Manually

1. Open your repository on GitHub → **Actions** tab.
2. Select **Update GitHub Profile README** in the left sidebar.
3. Click **Run workflow** → **Run workflow**.
4. The job runs `scripts/update_readme.py` using GitHub's built-in `GITHUB_TOKEN` and commits only if `README.md` actually changed.

> **Note on Schedules:** The workflow is scheduled every 30 minutes (`*/30 * * * *`). GitHub Actions cron schedules can occasionally experience queue delays during peak load and are not guaranteed to run at the exact minute.

---

## 7. Troubleshooting

| Issue | Cause & Fix |
| :--- | :--- |
| `GitHub API rate limit or permission error (HTTP 403/429)` | Unauthenticated local calls hit 60 req/hr. Wait for reset or set `GITHUB_TOKEN` in your environment. Existing `README.md` is automatically preserved untouched. |
| `Expected exactly one START and END marker` | One of the `<!-- AUTO-REPOSITORIES:START -->` / `<!-- AUTO-REPOSITORIES:END -->` comments was accidentally deleted or duplicated in `README.md`. Restore both markers. |
| Workflow runs but makes no commit | Expected behavior when no repository metadata changed since the last sync (`git diff --quiet README.md`). |
| Workflow fails on `git push` with `403` | Enable **Read and write permissions** under **Settings → Actions → General → Workflow permissions**. |
| External stats card temporarily unavailable | Third-party SVG services (`github-readme-stats-fast`, `streak-stats`, `github-profile-summary-cards`) can occasionally throttle. All URLs in `README.md` can be swapped independently without affecting automation. |
