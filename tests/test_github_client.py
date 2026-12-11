from unittest.mock import MagicMock, patch

import pytest
from github import GithubException

from app.tools.github_client import create_pr_with_patch


def _github_repo():
    github = MagicMock()
    repo = MagicMock()
    repo.full_name = "owner/repo"
    repo.permissions.push = True
    repo.default_branch = "main"
    repo.get_branch.return_value.commit.sha = "base-sha"
    repo.get_git_ref.return_value = MagicMock()
    repo.get_contents.return_value.decoded_content.decode.return_value = (
        "def average(numbers):\n"
        "    return sum(numbers) / (len(numbers) + 1)\n"
    )
    repo.get_contents.return_value.sha = "file-sha"
    repo.create_pull.return_value.html_url = "https://github.com/owner/repo/pull/1"
    repo.create_pull.return_value.number = 1
    github.get_repo.return_value = repo
    github.get_user.return_value.login = "owner"
    return github, repo


PATCH_DIFF = """--- a/calculator.py
+++ b/calculator.py
@@ -1,2 +1,2 @@
 def average(numbers):
-    return sum(numbers) / (len(numbers) + 1)
+    return sum(numbers) / len(numbers)
"""


def test_create_pr_commits_patched_content_before_opening_pr():
    github, repo = _github_repo()
    with patch("app.tools.github_client.Github", return_value=github):
        url, number = create_pr_with_patch(
            "https://github.com/owner/repo",
            "fix/average",
            "Fix average",
            "Fixes the average calculation.",
            PATCH_DIFF,
        )

    repo.update_file.assert_called_once_with(
        path="calculator.py",
        message="fix: patch calculator.py",
        content="def average(numbers):\n    return sum(numbers) / len(numbers)\n",
        sha="file-sha",
        branch="fix/average",
    )
    repo.create_pull.assert_called_once()
    assert (url, number) == ("https://github.com/owner/repo/pull/1", 1)


@pytest.mark.parametrize("patch_diff", ["", "not a unified diff"])
def test_create_pr_rejects_patch_without_file_changes(patch_diff):
    github, repo = _github_repo()
    with patch("app.tools.github_client.Github", return_value=github):
        with pytest.raises(ValueError, match="no parseable file changes"):
            create_pr_with_patch(
                "https://github.com/owner/repo",
                "fix/average",
                "Fix average",
                "Fixes the average calculation.",
                patch_diff,
            )

    repo.create_git_ref.assert_not_called()
    repo.create_pull.assert_not_called()


def test_create_pr_falls_back_to_patch_file_if_hunk_cannot_be_applied():
    github, repo = _github_repo()
    file_ok = MagicMock()
    file_ok.decoded_content.decode.return_value = (
        "def average(numbers):\n"
        "    return sum(numbers) / (len(numbers) + 1)\n"
    )
    file_ok.sha = "file-sha"
    # resolve + read source file, then missing fixora_patch.diff on fallback
    repo.get_contents.side_effect = [
        file_ok,
        file_ok,
        GithubException(404, {"message": "Not Found"}, None),
    ]

    bad_diff = PATCH_DIFF.replace("len(numbers) + 1", "len(numbers) + 2")
    with patch("app.tools.github_client.Github", return_value=github):
        url, number = create_pr_with_patch(
            "https://github.com/owner/repo",
            "fix/average",
            "Fix average",
            "Fixes the average calculation.",
            bad_diff,
        )

    repo.create_file.assert_called_once()
    assert repo.create_file.call_args.kwargs["path"] == "fixora_patch.diff"
    repo.create_pull.assert_called_once()
    assert (url, number) == ("https://github.com/owner/repo/pull/1", 1)


def test_create_pr_applies_patch_despite_wrong_llm_indentation():
    github, repo = _github_repo()
    # File uses 4-space indent; LLM patch uses 8-space indent (common failure mode)
    repo.get_contents.return_value.decoded_content.decode.return_value = (
        "def calc_avg(numbers):\n"
        "    return sum(numbers) / (len(numbers) + 1)\n"
    )
    wrong_indent_diff = """--- a/calculator.py
+++ b/calculator.py
@@
-        return sum(numbers) / (len(numbers) + 1)
+        return sum(numbers) / len(numbers)
"""
    with patch("app.tools.github_client.Github", return_value=github):
        create_pr_with_patch(
            "https://github.com/owner/repo",
            "fix/average",
            "Fix average",
            "Fixes the average calculation.",
            wrong_indent_diff,
        )

    repo.update_file.assert_called_once()
    assert (
        repo.update_file.call_args.kwargs["content"]
        == "def calc_avg(numbers):\n    return sum(numbers) / len(numbers)\n"
    )
    repo.create_file.assert_not_called()
    repo.create_pull.assert_called_once()
