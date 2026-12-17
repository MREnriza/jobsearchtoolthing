/*
 * Job Tracker sync GitHub API client for Android (a port of
 * src/job_tracker_app/sync_api.py). Uses the GitHub contents API
 * only: list/get/create/update/delete files in the private sync
 * repo. Exposes JT_SYNC_API (or CommonJS export in Node tests).
 */
(function (global) {
  "use strict";

  const JSON_ACCEPT = "application/vnd.github+json";

  class GitHubAPIError extends Error {
  }

  function parseRepo(value) {
    value = String(value || "").trim();
    if (!value) throw new Error("A repository is required.");
    if (value.includes("://")) {
      value = value.split("://")[1];
      if (value.includes("/")) value = value.slice(value.indexOf("/") + 1);
    }
    value = value.replace(/\.git$/, "").replace(/^\/+|\/+$/g, "");
    if (!value.includes("/")) throw new Error("Not a repository: " + value);
    const parts = value.split("/");
    return parts[0] + "/" + parts[1];
  }

  function base64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i) & 0xff;
    return bytes;
  }

  function bytesToBase64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + chunk)));
    }
    return btoa(binary);
  }

  class GitHubClient {
    constructor(repo, token, apiBase) {
      if (!token) throw new Error("A GitHub token is required.");
      this.repo = parseRepo(repo);
      this.apiBase = String(apiBase || "https://api.github.com").replace(/\/+$/, "");
      this.token = token;
    }

    _url(path) {
      let url = this.apiBase + "/repos/" + this.repo;
      if (path) url += "/" + String(path).replace(/^\/+|\/+$/g, "");
      return url;
    }

    async _request(method, path, data, allow404, accept) {
      const headers = {
        Authorization: "Bearer " + this.token,
        Accept: accept || JSON_ACCEPT,
        "X-GitHub-Api-Version": "2022-11-28",
      };
      if (data !== undefined) headers["Content-Type"] = "application/json";
      const options = { method: method, headers: headers };
      if (data !== undefined) options.body = data;
      let response;
      try {
        response = await fetch(this._url(path), options);
      } catch (e) {
        throw new GitHubAPIError("Could not reach GitHub: " + e.message);
      }
      if (!response.ok) {
        if (allow404 && response.status === 404) return null;
        let detail = "";
        try {
          const body = await response.json();
          if (body && body.message) detail = " (" + body.message + ")";
        } catch (e) { /* ignore */ }
        throw new GitHubAPIError(
          "GitHub API error " + response.status + detail + " (" + method + " " + this._url(path) + ")"
        );
      }
      if (accept === "application/vnd.github.raw") {
        return new Uint8Array(await response.arrayBuffer());
      }
      return await response.json();
    }

    async listFiles() {
      // Check the repo itself first so "not found" is distinguished from
      // "empty": the contents endpoint 404s for both.
      if ((await this._request("GET", "", undefined, true)) === null) {
        throw new GitHubAPIError(
          "Repository not found: check the repository name and that the " +
          "token's repository access includes it."
        );
      }
      const entries = await this._request("GET", "contents", undefined, true);
      if (entries === null) return []; // Empty repository.
      if (!Array.isArray(entries)) throw new GitHubAPIError("File listing is not a JSON array.");
      return entries.map((entry) => entry && entry.name).filter((n) => typeof n === "string");
    }

    async getFile(path) {
      const entry = await this._request("GET", "contents/" + path, undefined, true);
      if (!entry) return null;
      if (!entry.sha) throw new GitHubAPIError("Unexpected file metadata for " + path);
      // The JSON API returns empty content for files over 1 MB;
      // fetch those bytes with the raw media type instead.
      if (entry.encoding === "none" || !entry.content) {
        if (!entry.size) return { sha: entry.sha, data: new Uint8Array(0) };
        const raw = await this._request(
          "GET", "contents/" + path, undefined, false, "application/vnd.github.raw");
        return { sha: entry.sha, data: raw };
      }
      let data;
      try {
        data = base64ToBytes(entry.content);
      } catch (e) {
        throw new GitHubAPIError("Bad base64 content for " + path);
      }
      return { sha: entry.sha, data: data };
    }

    async putFile(path, data, sha, message) {
      const payload = { message: message || ("Update " + path), content: bytesToBase64(data) };
      if (sha !== undefined && sha !== null) payload.sha = sha;
      const result = await this._request("PUT", "contents/" + path, JSON.stringify(payload));
      // The API nests the file's sha under "content" (there is also a
      // commit sha, which is not what getFile returns).
      if (!result || !result.content || !result.content.sha) {
        throw new GitHubAPIError("File write response missing sha: " + path);
      }
      return result.content.sha;
    }

    async deleteFile(path, sha, message) {
      const payload = { message: message || ("Delete " + path), sha: sha };
      await this._request("DELETE", "contents/" + path, JSON.stringify(payload));
    }
  }

  const api = { GitHubClient, parseRepo, GitHubAPIError };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else global.JT_SYNC_API = api;
})(typeof window !== "undefined" ? window : globalThis);
