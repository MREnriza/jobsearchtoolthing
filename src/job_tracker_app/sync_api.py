"""GitHub REST API client for the private sync repository.

Only the handful of contents-API endpoints are used:

- ``GET  /repos/{owner}/{repo}`` to check that the token can see the repo.
- ``GET  /repos/{owner}/{repo}/contents`` (no path) to list files
  (``404`` -> empty repo).
- ``GET  /repos/{owner}/{repo}/contents/{path}`` (JSON) to read a
  file's bytes (``404`` -> missing). Files over 1 MB come back empty
  from the JSON API, so they are re-fetched with the raw media type.
- ``PUT  /repos/{owner}/{repo}/contents/{path}`` with a JSON body
  (``{"message", "content": <base64>, "sha"?}``) to create or update;
  the response nests the file sha under ``content``.
- ``DELETE /repos/{owner}/{repo}/contents/{path}`` to remove a file.

Authentication is a personal access token (fine-grained, Contents
read/write on the private repo only). No other GitHub features are
used, so the token never needs more scopes.
"""

import base64
import json
import urllib.error
import urllib.request

JSON_ACCEPT = "application/vnd.github+json"


class GitHubAPIError(Exception):
    """A GitHub API request failed (non-404, network, or bad payload)."""


def parse_repo(value):
    """Normalise ``owner/repo`` or a full GitHub URL to ``owner/repo``."""
    value = (value or "").strip()
    if not value:
        raise ValueError("A repository is required.")
    if "://" in value:
        value = value.split("://", 1)[1]
        if "/" in value:
            value = value.split("/", 1)[1]
    value = value.strip().removesuffix(".git").strip("/")
    if "/" not in value:
        raise ValueError(f"Not a repository: {value!r}")
    owner, repo = value.split("/", 1)
    return f"{owner}/{repo}"


class GitHubClient:
    """Minimal read/write client for one repository."""

    def __init__(self, repo, token, api_base="https://api.github.com"):
        if not token:
            raise ValueError("A GitHub token is required.")
        self.repo = parse_repo(repo)
        self.api_base = api_base.rstrip("/")
        self.token = token

    # -- low-level --------------------------------------------------------
    def _url(self, path=""):
        url = f"{self.api_base}/repos/{self.repo}"
        if path:
            url += "/" + path.strip("/")
        return url

    def _request(self, method, path="", data=None, allow_404=False, accept=None):
        url = self._url(path)
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": accept or JSON_ACCEPT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return None, None
            detail = ""
            try:
                message = json.loads(exc.read().decode("utf-8", "replace")).get("message")
                if message:
                    detail = f" ({message})"
            except Exception:
                pass
            raise GitHubAPIError(
                f"GitHub API error {exc.code}: {exc.reason}{detail} ({method} {url})"
            ) from exc
        except urllib.error.URLError as exc:
            raise GitHubAPIError(f"Could not reach GitHub: {exc.reason}") from exc
        except ValueError as exc:
            raise GitHubAPIError(f"Invalid GitHub response: {exc}") from exc

    def _json(self, raw):
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubAPIError(f"Bad JSON from GitHub: {exc}") from exc

    # -- file operations --------------------------------------------------
    def list_files(self):
        """Return the repo's top-level file names (``[]`` for an empty repo)."""
        # Check the repo itself first so "not found" is distinguished from
        # "empty": the contents endpoint 404s for both.
        raw, _ = self._request("GET", allow_404=True)
        if raw is None:
            raise GitHubAPIError(
                "Repository not found: check the repository name and that the "
                "token's repository access includes it."
            )
        raw, _ = self._request("GET", "contents", allow_404=True)
        if raw is None:
            return []  # Empty repository: GitHub answers 404 for /contents.
        entries = self._json(raw)
        if not isinstance(entries, list):
            raise GitHubAPIError("File listing is not a JSON array.")
        return [entry.get("name") for entry in entries if isinstance(entry, dict)]

    def get_file(self, path):
        """Return ``(sha, bytes)`` for a file, or ``None`` if missing."""
        raw, _ = self._request("GET", f"contents/{path}", allow_404=True)
        if raw is None:
            return None
        entry = self._json(raw)
        if not isinstance(entry, dict) or not isinstance(entry.get("sha"), str):
            raise GitHubAPIError(f"Unexpected file metadata for {path}")
        # The JSON API returns an empty content for files over 1 MB;
        # fetch those bytes with the raw media type instead.
        if entry.get("encoding") == "none" or not entry.get("content"):
            if not entry.get("size"):
                return entry["sha"], b""
            raw, _ = self._request(
                "GET", f"contents/{path}", accept="application/vnd.github.raw")
            return entry["sha"], raw
        try:
            data = base64.b64decode(entry["content"])
        except Exception as exc:
            raise GitHubAPIError(f"Bad base64 content for {path}: {exc}") from exc
        return entry["sha"], data

    def put_file(self, path, data, sha=None, message=None):
        """Create (sha=None) or update (sha given) a file with bytes."""
        payload = {
            "message": message or f"Update {path}",
            "content": base64.b64encode(data).decode("ascii"),
        }
        if sha is not None:
            payload["sha"] = sha
        raw, _ = self._request("PUT", f"contents/{path}", data=json.dumps(payload).encode("utf-8"))
        result = self._json(raw)
        # The API nests the file's sha under "content" (there is also a
        # commit sha, which is not what get_file returns).
        try:
            return result["content"]["sha"]
        except (TypeError, KeyError):
            raise GitHubAPIError(f"File write response missing sha: {path}")

    def delete_file(self, path, sha, message=None):
        """Delete a file by path (the contents API requires its sha)."""
        payload = {"message": message or f"Delete {path}", "sha": sha}
        raw, _ = self._request("DELETE", f"contents/{path}", data=json.dumps(payload).encode("utf-8"))
        if raw is None:
            raise GitHubAPIError(f"Could not delete {path} (not found?)")
        self._json(raw)