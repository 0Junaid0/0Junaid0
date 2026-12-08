"""Unit test suite for scripts/update_readme.py.

Covers all 10 required scenarios:
1. Multiple repositories
2. No repositories
3. Missing descriptions
4. Missing languages
5. Forked repositories
6. Archived repositories
7. Deleted repositories (no stale entries remain)
8. API failures (existing README preserved)
9. Pagination across multiple pages
10. Preserving existing manually written README sections
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

# Allow importing scripts/update_readme.py directly
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import update_readme as updater  # noqa: E402


SAMPLE_README_TEMPLATE = """# Manual Header Section

Keep this custom intro untouched.

<!-- AUTO-REPOSITORIES:START -->
stale old content
<!-- AUTO-REPOSITORIES:END -->

## Manual Footer Section

Keep this contact block untouched.
"""


def make_repo(
    repo_id: int,
    name: str,
    *,
    description: str | None = "Sample description",
    language: str | None = "Python",
    stars: int = 0,
    forks: int = 0,
    size: int = 100,
    fork: bool = False,
    archived: bool = False,
    pushed_at: str = "2026-12-07T08:00:00Z",
    updated_at: str = "2026-12-07T08:00:00Z",
) -> dict[str, Any]:
    return {
        "id": repo_id,
        "name": name,
        "full_name": f"0Junaid0/{name}",
        "html_url": f"https://github.com/0Junaid0/{name}",
        "description": description,
        "language": language,
        "stargazers_count": stars,
        "forks_count": forks,
        "size": size,
        "fork": fork,
        "archived": archived,
        "pushed_at": pushed_at,
        "updated_at": updated_at,
    }


def mock_http_from_pages(pages: dict[str, tuple[int, dict[str, str], list[dict[str, Any]]]]):
    """Build a mock http_get callable backed by a URL -> (status, headers, payload) map."""

    def _http_get(url: str, headers: dict[str, str], timeout: int):
        if url not in pages:
            raise updater.GitHubAPIError(f"Unexpected URL in test: {url}")
        status, resp_headers, payload = pages[url]
        return status, resp_headers, json.dumps(payload).encode("utf-8")

    return _http_get


class TestUpdateReadme(unittest.TestCase):
    def _write_temp_readme(self, content: str = SAMPLE_README_TEMPLATE) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        readme = Path(tmp.name) / "README.md"
        readme.write_text(content, encoding="utf-8")
        return readme

    def test_01_multiple_repositories_and_sorting(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages(
            {
                url: (
                    200,
                    {},
                    [
                        make_repo(1, "OlderRepo", pushed_at="2025-05-01T00:00:00Z", stars=1),
                        make_repo(2, "TaskFlow", pushed_at="2026-12-07T08:07:01Z", stars=5),
                        make_repo(3, "MyoneZ", pushed_at="2026-10-27T16:32:04Z", stars=2),
                    ],
                )
            }
        )
        cfg = updater.UpdaterConfig(readme_path=readme)
        changed = updater.update_readme_file(cfg, http_get=http_get)
        self.assertTrue(changed)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("[**TaskFlow**](https://github.com/0Junaid0/TaskFlow)", content)
        self.assertIn("[**MyoneZ**](https://github.com/0Junaid0/MyoneZ)", content)
        self.assertLess(content.index("TaskFlow"), content.index("MyoneZ"))
        self.assertLess(content.index("MyoneZ"), content.index("OlderRepo"))
        self.assertNotIn("stale old content", content)

    def test_02_no_repositories(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages({url: (200, {}, [])})
        cfg = updater.UpdaterConfig(readme_path=readme)

        changed = updater.update_readme_file(cfg, http_get=http_get)
        self.assertTrue(changed)
        content = readme.read_text(encoding="utf-8")
        self.assertIn("No matching public repositories found", content)
        self.assertNotIn("stale old content", content)

    def test_03_missing_descriptions(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages(
            {url: (200, {}, [make_repo(1, "NoDescRepo", description=None)])}
        )
        cfg = updater.UpdaterConfig(readme_path=readme)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("_No description provided._", content)

    def test_04_missing_languages(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages(
            {url: (200, {}, [make_repo(1, "DocsOnly", language=None)])}
        )
        cfg = updater.UpdaterConfig(readme_path=readme)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("| [**DocsOnly**](https://github.com/0Junaid0/DocsOnly) | Sample description | — |", content)

    def test_05_forked_repositories_excluded(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages(
            {
                url: (
                    200,
                    {},
                    [
                        make_repo(1, "OriginalRepo", fork=False),
                        make_repo(2, "voluntree2.0", fork=True),
                    ],
                )
            }
        )
        cfg = updater.UpdaterConfig(readme_path=readme, exclude_forks=True)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("OriginalRepo", content)
        self.assertNotIn("voluntree2.0", content)

    def test_06_archived_and_empty_repositories_excluded(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages(
            {
                url: (
                    200,
                    {},
                    [
                        make_repo(1, "ActiveRepo", archived=False, size=42),
                        make_repo(2, "OldArchived", archived=True, size=42),
                        make_repo(3, "EmptyRepo", archived=False, size=0),
                    ],
                )
            }
        )
        cfg = updater.UpdaterConfig(readme_path=readme)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("ActiveRepo", content)
        self.assertNotIn("OldArchived", content)
        self.assertNotIn("EmptyRepo", content)

    def test_07_deleted_repository_disappears_on_refresh(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        cfg = updater.UpdaterConfig(readme_path=readme)

        # First run: two repos present
        http_first = mock_http_from_pages(
            {
                url: (
                    200,
                    {},
                    [
                        make_repo(1, "TaskFlow"),
                        make_repo(2, "TempToDelete"),
                    ],
                )
            }
        )
        updater.update_readme_file(cfg, http_get=http_first)
        self.assertIn("TempToDelete", readme.read_text(encoding="utf-8"))

        # Second run: TempToDelete removed from GitHub
        http_second = mock_http_from_pages({url: (200, {}, [make_repo(1, "TaskFlow")])})
        updater.update_readme_file(cfg, http_get=http_second)
        final_content = readme.read_text(encoding="utf-8")
        self.assertIn("TaskFlow", final_content)
        self.assertNotIn("TempToDelete", final_content)

    def test_08_api_failure_preserves_existing_readme(self) -> None:
        readme = self._write_temp_readme()
        before = readme.read_text(encoding="utf-8")

        def failing_http(url: str, headers: dict[str, str], timeout: int):
            raise updater.GitHubAPIError("HTTP 403 rate limit exceeded")

        cfg = updater.UpdaterConfig(readme_path=readme)
        with self.assertRaises(updater.GitHubAPIError):
            updater.update_readme_file(cfg, http_get=failing_http)

        self.assertEqual(readme.read_text(encoding="utf-8"), before)

    def test_09_pagination_follows_next_link(self) -> None:
        readme = self._write_temp_readme()
        page1 = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        page2 = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated&page=2"
        http_get = mock_http_from_pages(
            {
                page1: (
                    200,
                    {"link": f'<{page2}>; rel="next", <{page2}>; rel="last"'},
                    [make_repo(1, "PageOneRepo", pushed_at="2026-12-01T00:00:00Z")],
                ),
                page2: (
                    200,
                    {},
                    [make_repo(2, "PageTwoRepo", pushed_at="2026-12-08T00:00:00Z")],
                ),
            }
        )
        cfg = updater.UpdaterConfig(readme_path=readme)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertIn("PageOneRepo", content)
        self.assertIn("PageTwoRepo", content)
        # PageTwoRepo has newer pushed_at so it should sort first
        self.assertLess(content.index("PageTwoRepo"), content.index("PageOneRepo"))

    def test_10_manual_sections_preserved_and_missing_markers_rejected(self) -> None:
        readme = self._write_temp_readme()
        url = "https://api.github.com/users/0Junaid0/repos?type=owner&per_page=100&sort=updated"
        http_get = mock_http_from_pages({url: (200, {}, [make_repo(1, "TaskFlow")])})
        cfg = updater.UpdaterConfig(readme_path=readme)
        updater.update_readme_file(cfg, http_get=http_get)

        content = readme.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("# Manual Header Section\n\nKeep this custom intro untouched.\n\n<!-- AUTO-REPOSITORIES:START -->"))
        self.assertTrue(content.endswith("<!-- AUTO-REPOSITORIES:END -->\n\n## Manual Footer Section\n\nKeep this contact block untouched.\n"))

        # Missing markers must raise ReadmeMarkerError without modifying file
        broken_readme = self._write_temp_readme("# No markers here\n")
        broken_cfg = updater.UpdaterConfig(readme_path=broken_readme)
        with self.assertRaises(updater.ReadmeMarkerError):
            updater.update_readme_file(broken_cfg, http_get=http_get)
        self.assertEqual(broken_readme.read_text(encoding="utf-8"), "# No markers here\n")


if __name__ == "__main__":
    unittest.main()
