"""Unit tests for the cross-device sync core (merge logic, store
conversions, base snapshot) and the GitHub API client.

Run from the repo root with::

    py -m unittest discover -s tests -v
"""
import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import job_tracker_app.app_core as c
from job_tracker_app import sync as s_sync
from job_tracker_app import sync_core as sc
from job_tracker_app.sync_api import GitHubAPIError, GitHubClient, parse_repo


def row(role="Dev", company="Acme", country="NL", status="Applied", date="2026-01-01 09:00:00"):
    return {"role": role, "company": company, "country": country,
            "status": status, "date": date}


def state(jobs=None, person=None, ai=None, cv=None):
    return {
        "jobs": jobs if jobs is not None else [],
        "person": person if person is not None else {},
        "ai": ai if ai is not None else {},
        "cv": cv,
    }


PERSON = {"name": "Ada", "email": "ada@example.com", "phone": "+31 6 123", "location": "Enschede, NL",
          "current_role": "", "experience": "", "strength_1": "", "strength_2": "", "strength_3": "",
          "employer_context": "", "achievement_1": "", "achievement_2": "", "achievement_3": ""}
AI = {"provider": "groq", "base_url": "https://api.groq.com/openai/v1", "model": "auto", "api_key": "k"}


class RowIdentityTests(unittest.TestCase):
    def test_identity_ignores_case_and_extra_spaces(self):
        self.assertEqual(sc.row_identity(row(role="  dev ")), sc.row_identity(row(role="DEV")))

    def test_identity_ignores_accents(self):
        self.assertEqual(sc.row_identity(row(company="Résumé")), sc.row_identity(row(company="Resume")))

    def test_identity_uses_date(self):
        self.assertNotEqual(sc.row_identity(row(date="2026-01-01 09:00:00")),
                             sc.row_identity(row(date="2026-01-02 09:00:00")))


class MergeJobsTests(unittest.TestCase):
    def setUp(self):
        self.base = [row()]
        self.remote = [row()]

    def test_unchanged_on_both_sides(self):
        merged, conflicts = sc.merge_jobs(self.base, self.base, self.remote)
        self.assertEqual(merged, self.base)
        self.assertEqual(conflicts, [])

    def test_local_change_wins_when_remote_unchanged(self):
        local = [row(status="Interviewing")]
        merged, conflicts = sc.merge_jobs(self.base, local, self.remote)
        self.assertEqual(merged[0]["status"], "Interviewing")
        self.assertEqual(conflicts, [])

    def test_remote_change_wins_when_local_unchanged(self):
        remote = [row(status="Offer")]
        merged, conflicts = sc.merge_jobs(self.base, self.base, remote)
        self.assertEqual(merged[0]["status"], "Offer")
        self.assertEqual(conflicts, [])

    def test_both_changed_same_field_recorded_local_wins(self):
        local = [row(status="Interviewing")]
        remote = [row(status="Offer")]
        merged, conflicts = sc.merge_jobs(self.base, local, remote)
        self.assertEqual(merged[0]["status"], "Interviewing")  # local wins
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["type"], "job_field_conflict")
        self.assertEqual(conflicts[0]["field"], "status")

    def test_field_divergent_other_field_local_wins(self):
        local = [row(country="Belgium")]
        remote = [row(country="France")]
        merged, conflicts = sc.merge_jobs(self.base, local, remote)
        self.assertEqual(merged[0]["country"], "Belgium")
        self.assertEqual(len(conflicts), 1)

    def test_one_side_field_change_applied(self):
        local = [row(country="Belgium")]
        merged, _ = sc.merge_jobs(self.base, local, self.remote)
        self.assertEqual(merged[0]["country"], "Belgium")

    def test_local_delete_only(self):
        merged, conflicts = sc.merge_jobs(self.base, [], self.remote)
        self.assertEqual(merged, [])
        self.assertEqual(conflicts, [])

    def test_remote_delete_only(self):
        merged, conflicts = sc.merge_jobs(self.base, self.base, [])
        self.assertEqual(merged, [])
        self.assertEqual(conflicts, [])

    def test_delete_conflicts_with_remote_edit(self):
        remote = [row(status="Rejected")]
        merged, conflicts = sc.merge_jobs(self.base, [], remote)
        # The modified row is kept; the conflict is recorded.
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["status"], "Rejected")
        self.assertEqual(len(conflicts), 1)

    def test_local_edit_conflicts_with_remote_delete(self):
        local = [row(status="Rejected")]
        merged, conflicts = sc.merge_jobs(self.base, local, [])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["status"], "Rejected")
        self.assertEqual(len(conflicts), 1)

    def test_both_add_same_row_records_conflict_local_wins(self):
        extra = row(role="QA", company="Beta")
        merged, conflicts = sc.merge_jobs([], [extra], [row(role="QA", company="Beta", status="Offer")])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["status"], "Applied")  # local wins
        self.assertEqual(len(conflicts), 1)

    def test_both_add_different_rows_kept(self):
        a = row(role="QA", company="Beta")
        b = row(role="PM", company="Gamma")
        merged, conflicts = sc.merge_jobs([], [a], [b])
        self.assertEqual(merged, [a, b])
        self.assertEqual(conflicts, [])


class MergeValueTests(unittest.TestCase):
    def test_one_side_change(self):
        base = {"name": "a"}
        local = {"name": "a"}
        remote = {"name": "c"}
        value, conflict = sc.merge_value(base, local, remote)
        self.assertEqual(value, {"name": "c"})
        self.assertIsNone(conflict)

    def test_both_changed_differing_records_conflict_local_wins(self):
        base = {"name": "a"}
        local = {"name": "b"}
        remote = {"name": "c"}
        value, conflict = sc.merge_value(base, local, remote)
        self.assertEqual(value, {"name": "b"})
        self.assertIsNotNone(conflict)
        self.assertEqual(conflict["type"], "conflict")

    def test_both_changed_same_value(self):
        base = {"name": "a"}
        local = {"name": "b"}
        remote = {"name": "b"}
        value, conflict = sc.merge_value(base, local, remote)
        self.assertEqual(value, {"name": "b"})
        self.assertIsNone(conflict)

    def test_cv_bytes(self):
        base = None
        local = b"local"
        remote = None
        value, conflict = sc.merge_value(base, local, remote)
        self.assertEqual(value, b"local")
        self.assertIsNone(conflict)


class MergeDictFieldsTests(unittest.TestCase):
    def test_key_kept_when_other_device_edits_model(self):
        base = {"model": "m1", "api_key": "K"}
        local = {"model": "m1", "api_key": "K"}   # unchanged here
        remote = {"model": "m2", "api_key": ""}   # phone edited model, key field empty
        merged, conflicts = sc.merge_dict_fields(
            base, local, remote, "ai", secret_fields=("api_key",))
        self.assertEqual(merged["model"], "m2")
        self.assertEqual(merged["api_key"], "K")
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["field"], "api_key")

    def test_empty_side_never_deletes_key(self):
        merged, _ = sc.merge_dict_fields(
            {"api_key": "K"}, {"api_key": ""}, {"api_key": "K"},
            "ai", secret_fields=("api_key",))
        self.assertEqual(merged["api_key"], "K")

    def test_both_sides_clear(self):
        merged, _ = sc.merge_dict_fields(
            {"api_key": "K"}, {"api_key": ""}, {"api_key": ""},
            "ai", secret_fields=("api_key",))
        self.assertEqual(merged["api_key"], "")

    def test_different_fields_merge_independently(self):
        merged, conflicts = sc.merge_dict_fields(
            {"name": "a", "email": "e1"},
            {"name": "b", "email": "e1"},
            {"name": "a", "email": "e2"},
            "person")
        self.assertEqual(merged, {"name": "b", "email": "e2"})
        self.assertEqual(conflicts, [])

    def test_missing_remote_key_is_unchanged(self):
        merged, _ = sc.merge_dict_fields(
            {"name": "a", "email": "e1"}, {"name": "a", "email": "e1"},
            {"name": "c"}, "person")
        self.assertEqual(merged["email"], "e1")

    def test_both_change_same_field_conflict_local_wins(self):
        merged, conflicts = sc.merge_dict_fields(
            {"name": "a"}, {"name": "b"}, {"name": "c"}, "person")
        self.assertEqual(merged["name"], "b")
        self.assertEqual(conflicts[0]["type"], "person_field_conflict")
        self.assertEqual(conflicts[0]["field"], "name")


class MergeStatesTests(unittest.TestCase):
    def test_jobs_and_scalars(self):
        base = state([row()], PERSON, AI)
        local = state([row(status="Interviewing")], dict(PERSON, name="local"), AI)
        remote = state([row(status="Offer")], {"name": "remote"}, AI)
        merged, report = sc.merge_states(base, local, remote)
        self.assertEqual(merged["jobs"][0]["status"], "Interviewing")  # local wins conflict
        # person: both sides changed differently -> conflict, local wins
        self.assertEqual(merged["person"]["name"], "local")
        self.assertEqual(report["job_conflicts"][0]["type"], "job_field_conflict")
        self.assertTrue(report["person_conflict"])
        self.assertFalse(report["ai_conflict"])
        self.assertFalse(report["cv_conflict"])

    def test_ai_key_added_locally_kept_while_remote_edits_model(self):
        base = state([], {}, dict(AI, api_key=""))
        local = state([], {}, dict(AI, api_key="new"))
        remote = state([], {}, dict(AI, model="other"))
        merged, _ = sc.merge_states(base, local, remote)
        self.assertEqual(merged["ai"]["api_key"], "new")
        self.assertEqual(merged["ai"]["model"], "other")

    def test_ai_key_survives_partial_remote_file(self):
        base = state([], {}, AI)
        local = state([], {}, dict(AI, model="m2"))
        remote = state([], {}, {"provider": "groq", "base_url": AI["base_url"]})
        merged, _ = sc.merge_states(base, local, remote)
        self.assertEqual(merged["ai"]["api_key"], AI["api_key"])
        self.assertEqual(merged["ai"]["model"], "m2")

    def test_first_sync_base_empty(self):
        merged, report = sc.merge_states(sc.empty_state(), state([row()], PERSON, AI), sc.empty_state())
        self.assertEqual(merged["jobs"], [row()])
        self.assertEqual(merged["person"], PERSON)
        self.assertEqual(merged["ai"], AI)
        self.assertFalse(any(report.values()))


class StoreFileTests(unittest.TestCase):
    def test_roundtrip_with_cv(self):
        cv = b"%PDF-1.4 fake"
        s = state([row()], PERSON, AI, cv=cv)
        files = sc.state_to_store_files(s)
        self.assertEqual(set(files), {"jobs.csv", "person.json", "ai_settings.json", "cv.pdf"})
        back = sc.store_files_to_state(files)
        self.assertEqual(back["jobs"], [row()])
        self.assertEqual(back["person"], PERSON)
        self.assertEqual(back["ai"], AI)
        self.assertEqual(back["cv"], cv)

    def test_state_without_cv_has_no_cv_file(self):
        files = sc.state_to_store_files(state())
        self.assertNotIn("cv.pdf", files)

    def test_jobs_csv_is_utf8_bom_csv(self):
        files = sc.state_to_store_files(state([row()]))
        text = files["jobs.csv"].decode("utf-8-sig")
        self.assertIn("Job Role,Company", text)

    def test_store_files_to_state_reads_csv(self):
        s = state([row()])
        files = sc.state_to_store_files(s)
        back = sc.store_files_to_state(files)
        self.assertEqual(back["jobs"], [row()])


class BaseSnapshotTests(unittest.TestCase):
    def test_save_and_load(self):
        s = state([row()], PERSON, AI, cv=b"%PDF-1.4")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "base.json"
            sc.save_base(path, s)
            back = sc.load_base(path)
            self.assertEqual(back["jobs"], [row()])
            self.assertEqual(back["person"], PERSON)
            self.assertEqual(back["ai"], AI)
            self.assertEqual(back["cv"], b"%PDF-1.4")

    def test_load_missing(self):
        self.assertIsNone(sc.load_base(Path(tempfile.mkdtemp()) / "nope.json"))

    def test_load_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "base.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(sc.load_base(path))


class ReadApplicationsTextTests(unittest.TestCase):
    def test_roundtrip_via_bytes_writer(self):
        from job_tracker_app import app_core as core
        rows = [row()]
        data = core.applications_to_csv_bytes(rows)
        back, bad = core.read_applications_text(data.decode("utf-8-sig"), "")
        self.assertEqual(bad, 0)
        self.assertEqual(back, rows)

    def test_read_applications_text_matches_file_reader(self):
        from job_tracker_app import app_core as core
        text = "Job Role,Company,Country,Status,Date Applied\r\n" \
               "Dev,Acme,NL,Applied,2026-01-01 09:00:00\r\n"
        back, bad = core.read_applications_text(text, "")
        self.assertEqual(bad, 0)
        self.assertEqual(back, [row()])


class EffectiveSyncConfigTests(unittest.TestCase):
    def test_blank_token_keeps_saved(self):
        self.assertEqual(
            s_sync.effective_sync_config("o/r", "", {"repo": "o/r", "token": "saved"}),
            {"repo": "o/r", "token": "saved"})

    def test_typed_token_replaces_saved(self):
        self.assertEqual(
            s_sync.effective_sync_config("o/r", " new ", {"repo": "o/r", "token": "saved"}),
            {"repo": "o/r", "token": "new"})

    def test_blank_repo_keeps_saved(self):
        self.assertEqual(
            s_sync.effective_sync_config("", "", {"repo": "o/r", "token": "t"}),
            {"repo": "o/r", "token": "t"})

    def test_defaults_without_saved(self):
        self.assertEqual(
            s_sync.effective_sync_config("", "", None),
            {"repo": s_sync.DEFAULT_SYNC_CONFIG["repo"], "token": ""})


class ParseRepoTests(unittest.TestCase):
    def test_owner_repo(self):
        self.assertEqual(parse_repo("MREnriza/jobtrackerprivate"), "MREnriza/jobtrackerprivate")

    def test_full_url(self):
        self.assertEqual(parse_repo("https://github.com/MREnriza/jobtrackerprivate.git"),
                         "MREnriza/jobtrackerprivate")

    def test_bad(self):
        with self.assertRaises(ValueError):
            parse_repo("https://github.com/MREnriza")


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.headers = {}

    def read(self):
        if isinstance(self.payload, bytes):
            return self.payload
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GitHubClientTests(unittest.TestCase):
    def setUp(self):
        self.client = GitHubClient("MREnriza/jobtrackerprivate", "secret")

    def test_parse_repo_in_constructor(self):
        self.assertEqual(self.client.repo, "MREnriza/jobtrackerprivate")

    def test_missing_token_raises(self):
        with self.assertRaises(ValueError):
            GitHubClient("o/r", "")

    def test_get_file_missing_returns_none(self):
        import urllib.error
        err = urllib.error.HTTPError("url", 404, "Not Found", None, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertIsNone(self.client.get_file("jobs.csv"))

    def test_get_file_returns_sha_and_bytes(self):
        entry = {"sha": "abc", "content": base64.b64encode(b"hello").decode("ascii")}
        seen = []

        def fake_urlopen(req, timeout=None):
            seen.append(req.full_url)
            return FakeResponse(entry)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            result = self.client.get_file("jobs.csv")
        self.assertEqual(seen, ["https://api.github.com/repos/MREnriza/jobtrackerprivate/contents/jobs.csv"])
        self.assertIsNotNone(result)
        sha, data = result
        self.assertEqual(sha, "abc")
        self.assertEqual(data, b"hello")

    def test_get_file_large_uses_raw(self):
        entry = {"sha": "big", "content": "", "encoding": "none", "size": 5}
        accepts = []

        def fake_urlopen(req, timeout=None):
            accepts.append(req.get_header("Accept"))
            if len(accepts) == 1:
                return FakeResponse(entry)
            return FakeResponse(b"hello")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            sha, data = self.client.get_file("cv.pdf")
        self.assertEqual(sha, "big")
        self.assertEqual(data, b"hello")
        self.assertEqual(accepts[1], "application/vnd.github.raw")

    def test_put_file_sends_base64(self):
        sent = {}

        def fake_urlopen(req, timeout=None):
            sent["req"] = req
            return FakeResponse({"content": {"sha": "new"}, "commit": {"sha": "commit"}})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            sha = self.client.put_file("jobs.csv", b"data", message="Sync jobs.csv")
        self.assertEqual(sha, "new")
        self.assertTrue(sent["req"].full_url.endswith("/contents/jobs.csv"))
        body = json.loads(sent["req"].data.decode("utf-8"))
        self.assertEqual(base64.b64decode(body["content"]), b"data")
        self.assertEqual(body["message"], "Sync jobs.csv")
        self.assertNotIn("sha", body)

    def test_list_files_reads_contents(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            if req.full_url.endswith("/contents"):
                return FakeResponse([{"name": "jobs.csv"}, {"name": "person.json"}])
            return FakeResponse({"full_name": "MREnriza/jobtrackerprivate"})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(self.client.list_files(), ["jobs.csv", "person.json"])
        self.assertEqual(calls[0], "https://api.github.com/repos/MREnriza/jobtrackerprivate")
        self.assertEqual(calls[1], "https://api.github.com/repos/MREnriza/jobtrackerprivate/contents")

    def test_list_files_empty_repo_returns_empty(self):
        import urllib.error

        def fake_urlopen(req, timeout=None):
            if req.full_url.endswith("/contents"):
                raise urllib.error.HTTPError(
                    req.full_url, 404, "Not Found", None,
                    io.BytesIO(b'{"message": "This repository is empty."}'))
            return FakeResponse({"full_name": "MREnriza/jobtrackerprivate"})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(self.client.list_files(), [])

    def test_list_files_repo_not_visible(self):
        import urllib.error
        err = urllib.error.HTTPError(
            "url", 404, "Not Found", None, io.BytesIO(b'{"message": "Not Found"}'))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(GitHubAPIError):
                self.client.list_files()


class FakeClient:
    """Minimal GitHub contents-API fake."""

    def __init__(self, files):
        self.files = files
        self.puts = []
        self.deletes = []

    def get_file(self, path):
        if path in self.files:
            return ("sha-" + path, self.files[path])
        return None

    def put_file(self, path, data, sha=None, message=None):
        self.puts.append((path, data))
        self.files[path] = data
        return "sha-" + path

    def delete_file(self, path, sha=None, message=None):
        self.deletes.append((path, sha))
        self.files.pop(path, None)


class SyncOnceTests(unittest.TestCase):
    """End-to-end sync_once() with patched paths and a fake client."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jt_sync_once_"))
        cvdir = self.tmp / "userCV"
        cvdir.mkdir()
        (self.tmp / "job_tracker.csv").write_text(
            "Job Role,Company,Country,Status,Date Applied\r\n"
            "Dev,Acme,NL,Applied,2026-01-01 09:00:00\r\n")
        (self.tmp / "user_details.json").write_text(json.dumps(PERSON))
        (self.tmp / "ai_settings.json").write_text(json.dumps(AI))
        (cvdir / "cv.pdf").write_bytes(b"%PDF-local")
        (self.tmp / "sync_settings.json").write_text(json.dumps({"repo": "o/r", "token": "t"}))

        self._patches = [
            mock.patch.object(s_sync, "SYNC_SETTINGS_FILE", self.tmp / "sync_settings.json"),
            mock.patch.object(s_sync, "BASE_FILE", self.tmp / ".sync_base.json"),
            mock.patch.object(s_sync, "DATA_FILE", self.tmp / "job_tracker.csv"),
            mock.patch.object(s_sync, "AI_CONFIG_FILE", self.tmp / "ai_settings.json"),
            mock.patch.object(s_sync, "USER_CV_DIR", cvdir),
            mock.patch.object(c, "USER_DETAILS_FILE", self.tmp / "user_details.json"),
            mock.patch.object(c, "AI_CONFIG_FILE", self.tmp / "ai_settings.json"),
            mock.patch.object(c, "USER_CV_DIR", cvdir),
        ]
        for patch in self._patches:
            patch.start()
        self.addCleanup(lambda: [patch.stop() for patch in self._patches])

        self.client = FakeClient({})
        self._client_patch = mock.patch.object(s_sync, "GitHubClient", lambda repo, token: self.client)
        self._client_patch.start()
        self.addCleanup(self._client_patch.stop)

    def test_sync_pushes_local_state_and_applies_it(self):
        report = s_sync.sync_once()
        # All four store files were created in the (fake) remote.
        self.assertEqual(sorted(path for path, _ in self.client.puts),
                         ["ai_settings.json", "cv.pdf", "jobs.csv", "person.json"])
        # The merged state was applied to the local data files.
        rows, _ = c.read_applications(s_sync.DATA_FILE, blank_date="")
        self.assertEqual(rows, [row()])
        details = json.loads((self.tmp / "user_details.json").read_text(encoding="utf-8"))
        self.assertEqual(details, PERSON)
        cfg = json.loads((self.tmp / "ai_settings.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg, AI)
        cv_path = self.tmp / "userCV" / "cv.pdf"
        self.assertEqual(cv_path.read_bytes(), b"%PDF-local")
        # The base snapshot was stored.
        base = sc.load_base(self.tmp / ".sync_base.json")
        self.assertIsNotNone(base)
        self.assertEqual(base["jobs"], [row()])
        # No conflicts on a first sync with an empty remote.
        self.assertFalse(report["job_conflicts"] and report["job_conflicts"][0])
        # The local files already matched the merged state: nothing to rewrite.
        self.assertFalse(report["applied"])

    def test_second_sync_is_a_no_op(self):
        s_sync.sync_once()
        puts_before = len(self.client.puts)
        second = s_sync.sync_once()
        self.assertFalse(second["applied"])
        # Nothing changed remotely either: no extra commits.
        self.assertEqual(len(self.client.puts), puts_before)
        self.assertEqual(self.client.deletes, [])

    def test_remote_change_is_applied(self):
        s_sync.sync_once()  # establish the base snapshot
        remote_person = dict(PERSON, name="Remote")
        self.client.files["person.json"] = (
            json.dumps(remote_person) + "\n").encode("utf-8")
        report = s_sync.sync_once()
        self.assertTrue(report["applied"])
        details = json.loads((self.tmp / "user_details.json").read_text(encoding="utf-8"))
        self.assertEqual(details["name"], "Remote")

    def test_cv_delete_sends_sha(self):
        s_sync.sync_once()
        (self.tmp / "userCV" / "cv.pdf").unlink()  # CV genuinely removed
        s_sync.sync_once()
        self.assertEqual(self.client.deletes, [("cv.pdf", "sha-cv.pdf")])


if __name__ == "__main__":
    unittest.main()
