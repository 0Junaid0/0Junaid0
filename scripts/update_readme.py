#!/usr/bin/env python3
"""Automatically update the public repositories section of the GitHub Profile README.

Fetches public repositories for a GitHub user via the GitHub REST API (with full
pagination), filters and sorts them according to configuration, and replaces ONLY
the content between the AUTO-REPOSITORIES markers in README.md.

Uses only the Python 3 standard library for maximum reliability in GitHub Actions.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

START_MARKER = "<!-- AUTO-REPOSITORIES:START -->"
END_MARKER = "<!-- AUTO-REPOSITORIES:END -->"

DEFAULT_USERNAME = "0Junaid0"
DEFAULT_EXCLUDED_REPOS: frozenset[str] = frozenset(
    {
        "0Junaid0",
        "tests",
        "tests02",
        "ecommerce",
        "DevFolio",
    }
)

logger = logging.getLogger("update_readme")


class GitHubAPIError(RuntimeError):
    """Raised when the GitHub REST API fails, rate-limits, or returns invalid data."""


class ReadmeMarkerError(ValueError):
    """Raised when README.md is missing valid AUTO-REPOSITORIES markers."""


@dataclass(frozen=True)
class UpdaterConfig:
    """Configuration options controlling repository fetching, filtering, and rendering."""

    username: str = DEFAULT_USERNAME
    readme_path: Path = Path("README.md")
    max_repos: int = 8
    sort_by: str = "pushed_at"  # "pushed_at" | "updated_at" | "stars"
    exclude_forks: bool = True
    exclude_archived: bool = True
    exclude_empty: bool = True
    excluded_repos: frozenset[str] = field(default_factory=lambda: DEFAULT_EXCLUDED_REPOS)
    api_base_url: str = "https://api.github.com"
    timeout_seconds: int = 20


@dataclass(frozen=True)
class RepoRecord:
    """Normalized subset of GitHub repository metadata."""

    id: int
    name: str
    full_name: str
    html_url: str
    description: str
    language: str
    stars: int
    forks: int
    size: int
    fork: bool
    archived: bool
    updated_at: str
    pushed_at: str

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "RepoRecord":
        name = str(payload.get("name") or "").strip()
        full_name = str(payload.get("full_name") or name).strip()
        html_url = str(payload.get("html_url") or "").strip()
        raw_desc = payload.get("description")
        description = str(raw_desc).strip() if raw_desc else ""
        raw_lang = payload.get("language")
        language = str(raw_lang).strip() if raw_lang else ""

        return cls(
            id=int(payload.get("id") or 0),
            name=name,
            full_name=full_name,
            html_url=html_url,
            description=description,
            language=language,
            stars=int(payload.get("stargazers_count") or 0),
            forks=int(payload.get("forks_count") or 0),
            size=int(payload.get("size") or 0),
            fork=bool(payload.get("fork", False)),
            archived=bool(payload.get("archived", False)),
            updated_at=str(payload.get("updated_at") or ""),
            pushed_at=str(payload.get("pushed_at") or payload.get("updated_at") or ""),
        )


def parse_next_link(link_header: str | None) -> str | None:
    """Extract the `rel="next"` URL from a GitHub REST API Link header."""
    if not link_header:
        return None
    for part in link_header.split(","):
        match = re.search(r'<([^>]+)>\s*;\s*rel="next"', part.strip())
        if match:
            return match.group(1)
    return None


def _default_http_get(
    url: str, headers: dict[str, str], timeout: int
) -> tuple[int, dict[str, str], bytes]:
    """Perform a standard-library HTTP GET request."""
    req = Request(url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            body = resp.read()
            return status, resp_headers, body
    except HTTPError as exc:
        body_preview = ""
        try:
            body_preview = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        if exc.code in (403, 429):
            raise GitHubAPIError(
                f"GitHub API rate limit or permission error (HTTP {exc.code}): {body_preview}"
            ) from exc
        raise GitHubAPIError(
            f"GitHub API returned HTTP {exc.code} for {url}: {body_preview}"
        ) from exc
    except URLError as exc:
        raise GitHubAPIError(f"Network error contacting GitHub API ({url}): {exc.reason}") from exc
    except TimeoutError as exc:
        raise GitHubAPIError(f"Request timed out contacting GitHub API ({url})") from exc


HttpGetFn = Callable[[str, dict[str, str], int], tuple[int, dict[str, str], bytes]]


def fetch_public_repositories(
    config: UpdaterConfig,
    token: str | None = None,
    http_get: HttpGetFn = _default_http_get,
) -> list[RepoRecord]:
    """Fetch all public repositories for `config.username`, following pagination links."""
    headers: dict[str, str] = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{config.username}-profile-readme-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url: str | None = (
        f"{config.api_base_url.rstrip('/')}/users/{config.username}/repos"
        "?type=owner&per_page=100&sort=updated"
    )
    all_repos: list[RepoRecord] = []
    seen_urls: set[str] = set()
    page_count = 0
    max_pages = 20

    while url and page_count < max_pages:
        if url in seen_urls:
            break
        seen_urls.add(url)
        page_count += 1

        status, resp_headers, body = http_get(url, headers, config.timeout_seconds)
        if status != 200:
            raise GitHubAPIError(f"Unexpected HTTP status {status} from {url}")

        try:
            decoded = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubAPIError(f"Invalid JSON payload from GitHub API ({url})") from exc

        if not isinstance(decoded, list):
            raise GitHubAPIError(f"Expected list of repositories from GitHub API, got {type(decoded).__name__}")

        for item in decoded:
            if isinstance(item, dict) and item.get("name"):
                all_repos.append(RepoRecord.from_api(item))

        url = parse_next_link(resp_headers.get("link"))

    return all_repos


def filter_and_sort_repositories(
    repos: Iterable[RepoRecord], config: UpdaterConfig
) -> list[RepoRecord]:
    """Deduplicate, filter, sort, and slice repositories according to config."""
    excluded_lower = {name.lower() for name in config.excluded_repos}
    seen_keys: set[str] = set()
    filtered: list[RepoRecord] = []

    for repo in repos:
        key = repo.full_name.lower() if repo.full_name else repo.name.lower()
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)

        if repo.name.lower() in excluded_lower:
            continue
        if config.exclude_forks and repo.fork:
            continue
        if config.exclude_archived and repo.archived:
            continue
        if config.exclude_empty and repo.size <= 0:
            continue

        filtered.append(repo)

    if config.sort_by == "stars":
        filtered.sort(key=lambda r: (r.stars, r.pushed_at, r.name.lower()), reverse=True)
    elif config.sort_by == "updated_at":
        filtered.sort(key=lambda r: (r.updated_at, r.stars, r.name.lower()), reverse=True)
    else:
        filtered.sort(key=lambda r: (r.pushed_at, r.stars, r.name.lower()), reverse=True)

    return filtered[: max(0, config.max_repos)]


def _sanitize_cell(text: str, max_len: int = 110) -> str:
    """Escape Markdown table pipes/newlines and clamp length cleanly."""
    cleaned = re.sub(r"\s+", " ", text).replace("|", "\\|").strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _format_date(iso_str: str) -> str:
    """Format an ISO-8601 timestamp as YYYY-MM-DD."""
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return iso_str[:10]


def render_repositories_markdown(
    repos: list[RepoRecord], username: str, total_public_count: int | None = None
) -> str:
    """Render the Markdown table placed between AUTO-REPOSITORIES markers."""
    if not repos:
        return (
            "_No matching public repositories found at this time._\n\n"
            f"[View all repositories on GitHub &rarr;](https://github.com/{username}?tab=repositories)"
        )

    lines = [
        "| Repository | Description | Language | Stars | Forks | Updated |",
        "| :--- | :--- | :--- | :---: | :---: | :---: |",
    ]

    for repo in repos:
        name_link = f"[**{repo.name}**]({repo.html_url})"
        desc = _sanitize_cell(repo.description) if repo.description else "_No description provided._"
        lang = f"`{repo.language}`" if repo.language else "—"
        updated = _format_date(repo.pushed_at or repo.updated_at)
        lines.append(
            f"| {name_link} | {desc} | {lang} | {repo.stars} | {repo.forks} | {updated} |"
        )

    summary_suffix = (
        f"Showing {len(repos)} of {total_public_count} public repositories"
        if total_public_count is not None
        else f"Showing {len(repos)} repositories"
    )
    lines.append("")
    lines.append(
        f"<sub>{summary_suffix} &bull; "
        f"<a href=\"https://github.com/{username}?tab=repositories\">View all repositories &rarr;</a></sub>"
    )
    return "\n".join(lines)


def replace_auto_section(readme_content: str, generated_markdown: str) -> str:
    """Replace ONLY the content between START_MARKER and END_MARKER."""
    start_count = readme_content.count(START_MARKER)
    end_count = readme_content.count(END_MARKER)

    if start_count != 1 or end_count != 1:
        raise ReadmeMarkerError(
            f"Expected exactly one {START_MARKER} and one {END_MARKER} marker "
            f"(found start={start_count}, end={end_count})."
        )

    start_idx = readme_content.index(START_MARKER)
    end_idx = readme_content.index(END_MARKER)
    if end_idx < start_idx:
        raise ReadmeMarkerError(f"{END_MARKER} appears before {START_MARKER}.")

    before = readme_content[: start_idx + len(START_MARKER)]
    after = readme_content[end_idx:]
    return f"{before}\n{generated_markdown.strip()}\n{after}"


def update_readme_file(
    config: UpdaterConfig,
    token: str | None = None,
    http_get: HttpGetFn = _default_http_get,
    dry_run: bool = False,
) -> bool:
    """Fetch repos, regenerate the auto section, and write README.md if changed.

    Returns True if README content changed, False otherwise.
    Preserves the existing README untouched if any API or marker error occurs.
    """
    if not config.readme_path.exists():
        raise FileNotFoundError(f"README file not found: {config.readme_path}")

    original_content = config.readme_path.read_text(encoding="utf-8")

    # Validate markers up front before hitting the API
    replace_auto_section(original_content, "validation")

    raw_repos = fetch_public_repositories(config, token=token, http_get=http_get)
    selected_repos = filter_and_sort_repositories(raw_repos, config)

    non_fork_count = sum(1 for r in raw_repos if not r.fork and not r.archived)
    generated = render_repositories_markdown(
        selected_repos,
        username=config.username,
        total_public_count=non_fork_count if raw_repos else None,
    )
    updated_content = replace_auto_section(original_content, generated)

    if updated_content == original_content:
        logger.info("No changes detected in %s.", config.readme_path)
        return False

    if dry_run:
        logger.info("Dry run: %s would be updated.", config.readme_path)
        return True

    config.readme_path.write_text(updated_content, encoding="utf-8", newline="\n")
    logger.info("Updated %s with %d repositories.", config.readme_path, len(selected_repos))
    return True


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automatically update the public repositories section in README.md."
    )
    parser.add_argument("--username", default=DEFAULT_USERNAME, help="GitHub username")
    parser.add_argument(
        "--readme",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "README.md",
        help="Path to README.md",
    )
    parser.add_argument(
        "--max-repos",
        type=int,
        default=8,
        help="Maximum number of repositories to display (default: 8)",
    )
    parser.add_argument(
        "--sort-by",
        choices=("pushed_at", "updated_at", "stars"),
        default="pushed_at",
        help="Sort criterion for repositories",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=sorted(DEFAULT_EXCLUDED_REPOS),
        help="Repository names to exclude from the automatic list",
    )
    parser.add_argument(
        "--include-forks",
        action="store_true",
        help="Include forked repositories",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and preview without modifying README.md",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = build_arg_parser().parse_args(argv)

    config = UpdaterConfig(
        username=args.username,
        readme_path=args.readme,
        max_repos=args.max_repos,
        sort_by=args.sort_by,
        exclude_forks=not args.include_forks,
        excluded_repos=frozenset(args.exclude),
    )
    token = os.environ.get("GITHUB_TOKEN") or None

    try:
        update_readme_file(config, token=token, dry_run=args.dry_run)
        return 0
    except (GitHubAPIError, ReadmeMarkerError, FileNotFoundError) as exc:
        logger.error("Failed to update README: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
