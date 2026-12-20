"""Unit tests for the non-GUI core in ``app_core``.

Run from the repo root with::

    py -m unittest discover -s tests -v

No display, network, or real ``user_data`` files are involved: every
file-based test works in a temporary directory.
"""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from job_tracker_app import app_core as c


class DateParsingTests(unittest.TestCase):
    def test_accepted_formats(self):
        self.assertEqual(c.parse_date("2026-12-01 09:30:00"), datetime(2026, 12, 1, 9, 30))
        self.assertEqual(c.parse_date("2026-12-01"), datetime(2026, 12, 1))
        self.assertEqual(c.parse_date("2026-12-01 09:30"), datetime(2026, 12, 1, 9, 30))
        self.assertEqual(c.parse_date("2026/12/01"), datetime(2026, 12, 1))
        self.assertEqual(c.parse_date("2026-12-01T09:30:00"), datetime(2026, 12, 1, 9, 30))
        self.assertEqual(c.parse_date(" 2026-12-01 09:30:00 "), datetime(2026, 12, 1, 9, 30))

    def test_rejected_formats(self):
        self.assertIsNone(c.parse_date("01-12-2026"))
        self.assertIsNone(c.parse_date("2026-13-01"))
        self.assertIsNone(c.parse_date(""))


class ApplicationsCsvTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jt_core_test_"))

    def _write(self, name, content):
        path = self.dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def test_roundtrip(self):
        rows = [{"role": "Dev, Senior", "company": "Acme, Inc", "country": "Netherlands",
                 "status": "Applied", "date": "2026-12-01 09:30:00"}]
        path = self.dir / "apps.csv"
        c.write_applications(path, rows)
        read_back, bad = c.read_applications(path)
        self.assertEqual(bad, 0)
        self.assertEqual(read_back, rows)

    def test_semicolon_and_header_aliases(self):
        path = self._write("semi.csv", "Position;Employer;Nation;Stage;AppliedOn\nDev;Acme;NL;Offer;2026-01-02\n")
        rows, bad = c.read_applications(path, blank_date="2026-01-01 00:00:00")
        self.assertEqual(bad, 0)
        self.assertEqual(rows, [{"role": "Dev", "company": "Acme", "country": "NL",
                                  "status": "Offer", "date": "2026-01-02 00:00:00"}])

    def test_tab_delimiter_and_defaults(self):
        path = self._write("tab.csv", "Job Role\tCompany\nDev\tAcme\n")
        rows, _ = c.read_applications(path, blank_date="2026-01-01 00:00:00")
        self.assertEqual(rows[0]["status"], "Applied")
        self.assertEqual(rows[0]["country"], "")

    def test_missing_required_columns_raises(self):
        path = self._write("bad.csv", "Job Role,Country\nDev,NL\n")
        with self.assertRaises(c.CsvFormatError):
            c.read_applications(path)

    def test_blank_rows_skipped_and_bad_dates_counted(self):
        path = self._write("rows.csv", "Job Role,Company,Date Applied\n,\nDev,Acme,02 Jan 2026\n")
        rows, bad = c.read_applications(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "02 Jan 2026")  # kept unchanged for the user to fix
        self.assertEqual(bad, 1)

    def test_bom_and_cp1252_encodings(self):
        bom = self._write("bom.csv", b"\xef\xbb\xbfJob Role,Company\nDev,Acme\n")
        rows, _ = c.read_applications(bom)
        self.assertEqual(rows[0]["company"], "Acme")
        cp = self._write("cp.csv", "Job Role,Company\nCafé Worker,Crème Corp\n".encode("cp1252"))
        rows, _ = c.read_applications(cp)
        self.assertEqual(rows[0]["company"], "Crème Corp")

    def test_empty_and_header_only(self):
        self.assertEqual(c.read_applications(self._write("empty.csv", "")), ([], 0))
        self.assertEqual(c.read_applications(self._write("hdr.csv", "Job Role,Company\n")), ([], 0))


class CompaniesCsvTests(unittest.TestCase):
    def test_parsing_and_blank_company_skipped(self):
        path = Path(tempfile.mkdtemp(prefix="jt_core_test_")) / "cos.csv"
        path.write_text("Company,Sector,KVK\nAcme,Tech,123\n,Tech,9\nGlobex,,456\n", encoding="utf-8")
        rows = c.read_companies(path)
        self.assertEqual(rows, [
            {"company": "Acme", "sector": "Tech", "entity": "", "kvk": "123", "city": ""},
            {"company": "Globex", "sector": "Other", "entity": "", "kvk": "456", "city": ""},
        ])

    def test_city_column_and_semicolon_separated_offices(self):
        path = Path(tempfile.mkdtemp(prefix="jt_core_test_")) / "cos.csv"
        path.write_text(
            'Company,Sector,KVK,City\n'
            'Acme,Tech,1,"Nijverdal; Zwolle"\n'
            'Globex,Tech,2,Amsterdam\n'
            'Initech,Tech,3,\n',
            encoding="utf-8")
        rows = c.read_companies(path)
        self.assertEqual(rows[0]["city"], "Nijverdal; Zwolle")
        self.assertEqual(c.company_cities(rows[0]), ["Nijverdal", "Zwolle"])
        self.assertEqual(c.company_cities(rows[2]), [])
        self.assertEqual(
            c.company_city_options(rows),
            [("amsterdam", "Amsterdam"), ("nijverdal", "Nijverdal"), ("zwolle", "Zwolle")])

    def test_missing_file_is_empty(self):
        self.assertEqual(c.read_companies(Path(tempfile.mkdtemp()) / "nope.csv"), [])

    def test_shipped_companies_csv_includes_cities(self):
        rows = c.read_companies(c.ASSETS_DIR / c.COMPANIES_CSV_NAME)
        self.assertGreater(len(rows), 3000)
        self.assertTrue(c.company_city_options(rows))
        # At least one company has several offices ("A;B" in its City cell).
        self.assertTrue(any(len(c.company_cities(row)) > 1 for row in rows))

    def test_write_round_trip_and_formula_guard(self):
        path = Path(tempfile.mkdtemp(prefix="jt_core_test_")) / "cos.csv"
        c.write_companies(path, [
            {"company": "=Acme", "sector": "Tech", "entity": "Acme B.V.", "kvk": "123",
             "city": "Nijverdal;Zwolle"},
            {"company": "Café", "sector": "", "entity": "", "kvk": "", "city": ""},
        ])
        raw = path.read_bytes().decode("utf-8-sig")
        self.assertIn("'=Acme", raw)
        self.assertIn("City", raw.splitlines()[0])
        rows = c.read_companies(path)
        self.assertEqual(rows[0], {"company": "'=Acme", "sector": "Tech",
                                   "entity": "Acme B.V.", "kvk": "123",
                                   "city": "Nijverdal;Zwolle"})
        self.assertEqual(rows[1]["sector"], "Other")

    def test_merge_companies_add_skips_by_name_and_replace_uses_import(self):
        existing = [{"company": "Acme", "sector": "Tech", "entity": "", "kvk": "1",
                     "city": "Utrecht"}]
        imported = [
            {"company": "ACME", "sector": "Other", "entity": "", "kvk": "9", "city": "Delft"},
            {"company": "Café", "sector": "Food", "entity": "", "kvk": "",
             "city": " Zwolle ; Nijverdal;zwolle "},
            {"company": "cafe", "sector": "Food", "entity": "", "kvk": "", "city": ""},
        ]
        merged = c.merge_companies(existing, imported, "add")
        self.assertEqual([r["company"] for r in merged["rows"]], ["Acme", "Café"])
        self.assertEqual((merged["added"], merged["skipped"]), (1, 1))
        # Duplicates keep the existing row (and its city).
        self.assertEqual(merged["rows"][0]["city"], "Utrecht")
        # City lists are trimmed and de-duplicated, keeping the semicolons.
        self.assertEqual(merged["rows"][1]["city"], "Zwolle;Nijverdal")
        replaced = c.merge_companies(existing, imported, "replace")
        self.assertEqual([r["company"] for r in replaced["rows"]], ["ACME", "Café"])

    def test_user_companies_csv_shadows_bundled_asset(self):
        folder = Path(tempfile.mkdtemp(prefix="jt_core_test_"))
        assets = folder / "assets"
        assets.mkdir()
        (assets / c.COMPANIES_CSV_NAME).write_text(
            "Company,Sector\nBundled,Tech\n", encoding="utf-8")
        user_data = folder / "user_data"
        with mock.patch.object(c, "ASSETS_DIR", assets), \
                mock.patch.object(c, "USER_DATA_DIR", user_data), \
                mock.patch.object(c, "USER_COMPANIES_CSV", user_data / "companies.csv"):
            self.assertEqual(c.active_companies_csv(), assets / c.COMPANIES_CSV_NAME)
            created = c.ensure_user_companies_csv()
            self.assertTrue(created.exists())
            self.assertEqual(c.active_companies_csv(), created)
            self.assertEqual(c.read_companies(created)[0]["company"], "Bundled")


class UrlTests(unittest.TestCase):
    def test_is_valid_url(self):
        self.assertTrue(c.is_valid_url("https://example.com/jobs/1"))
        self.assertTrue(c.is_valid_url("HTTPS://EXAMPLE.COM/P"))
        self.assertFalse(c.is_valid_url("ftp://x.com"))
        self.assertFalse(c.is_valid_url("example.com/jobs"))
        self.assertFalse(c.is_valid_url("https://"))
        self.assertFalse(c.is_valid_url("https://exa mple.com"))
        self.assertFalse(c.is_valid_url(""))

    def test_workday_cxs_url(self):
        self.assertEqual(
            c._workday_cxs_url("https://acme.wd1.myworkdayjobs.com/en-US/External/job/Amsterdam/Analyst_R1"),
            "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/External/job/Analyst_R1")
        self.assertIsNone(c._workday_cxs_url("https://example.com/job/Dev"))
        self.assertIsNone(c._workday_cxs_url("https://acme.wd1.myworkdayjobs.com/en-US/External/job/"))


class AiResultTests(unittest.TestCase):
    def test_parse_ai_json_variants(self):
        self.assertEqual(c.parse_ai_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(c.parse_ai_json('prose {"a": {"b": 2}} trailing'), {"a": {"b": 2}})
        with self.assertRaises(RuntimeError):
            c.parse_ai_json('[1, 2]')
        with self.assertRaises(RuntimeError):
            c.parse_ai_json('')

    def test_clean_letter_body_strips_salutation_and_signoff(self):
        body = "Dear Hiring Team,\n\nHello body.\n\nYours sincerely,\nJane"
        self.assertEqual(c.clean_letter_body(body), "Hello body.")

    def test_normalize_generic_recipient_uses_company(self):
        result = c.normalize_ai_result({
            "company_name": "ASML", "recipient_name": "Recruitment Team",
            "body": "Body text here."})
        self.assertEqual(result["recipient"], "ASML")
        self.assertEqual(result["recipient_type"], "company")

    def test_normalize_empty_body_raises(self):
        with self.assertRaises(RuntimeError):
            c.normalize_ai_result({"company_name": "ASML", "body": ""})

    def test_cover_salutation(self):
        self.assertEqual(c.cover_salutation({"recipient": "Jane Smith", "recipient_type": "person"}),
                         "Dear Jane Smith,")
        self.assertEqual(c.cover_salutation({"recipient": "ASML", "recipient_type": "company"}),
                         "Dear ASML Hiring Team,")
        self.assertEqual(c.cover_salutation({"recipient": "ASML Recruitment Team", "recipient_type": "company"}),
                         "Dear ASML Recruitment Team,")
        self.assertEqual(c.cover_salutation({}), "Dear Hiring Team,")

    def test_model_eligibility(self):
        self.assertTrue(c._is_text_generation_model("llama-3.3-70b-versatile"))
        self.assertFalse(c._is_text_generation_model("whisper-large-v3"))
        self.assertFalse(c._is_text_generation_model("some-tts-voice"))
        self.assertGreater(c._model_score("gpt-oss-120b"), c._model_score("llama-3.3-70b-versatile"))


VALID_DETAILS = {"name": "Jane Smith", "email": "jane.smith@company.nl",
                 "phone": "+31 6 1234 5678", "location": "Enschede, Netherlands"}


class UserDetailsValidationTests(unittest.TestCase):
    def test_valid_details_pass(self):
        self.assertEqual(c.validate_user_details(VALID_DETAILS), [])

    def test_example_email_rejected(self):
        errors = c.validate_user_details(dict(VALID_DETAILS, email="jane@example.org"))
        self.assertTrue(any("example" in e for e in errors), errors)

    def test_all_empty_reports_every_field(self):
        errors = c.validate_user_details({})
        self.assertEqual(len(errors), 4)

    def test_name_with_digit_rejected(self):
        errors = c.validate_user_details(dict(VALID_DETAILS, name="Jane2 Smith"))
        self.assertTrue(any(e.startswith("Name") for e in errors), errors)

    def test_location_needs_city_comma_country(self):
        errors = c.validate_user_details(dict(VALID_DETAILS, location="Enschede Netherlands"))
        self.assertTrue(any(e.startswith("City, Country") for e in errors), errors)
        errors = c.validate_user_details(dict(VALID_DETAILS, location="Enschede, Overijssel, Netherlands"))
        self.assertTrue(any(e.startswith("City, Country") for e in errors), errors)


class FilenameAndMatchingTests(unittest.TestCase):
    def test_safe_filename(self):
        self.assertEqual(c.safe_filename("ASML: Analyst/Staff?"), "ASML AnalystStaff")
        self.assertEqual(c.safe_filename("  "), "Cover Letter")
        self.assertEqual(c.safe_filename("...Hello..."), "Hello")
        self.assertLessEqual(len(c.safe_filename("a" * 120)), 90)

    def test_fold_loose_ignores_accents(self):
        self.assertEqual(c.fold_loose("Café"), "cafe")
        self.assertEqual(c.fold_loose("U.S.A."), "u.s.a.")

    def test_rank_matches_alias_and_prefix(self):
        items = [("United States", 0), ("Uzbekistan", 3), ("Netherlands", 2)]
        self.assertEqual(c.rank_matches("usa", items, c.COUNTRY_ALIASES), ["United States"])
        self.assertEqual(c.rank_matches("ned", items, c.COUNTRY_ALIASES)[0], "Netherlands")
        self.assertEqual(c.rank_matches("", items)[0], "Uzbekistan")  # most-used first


class DocxTests(unittest.TestCase):
    def test_write_filled_docx_replaces_all_placeholders(self):
        tmp = Path(tempfile.mkdtemp(prefix="jt_docx_test_"))
        out = tmp / "letter.docx"
        c.write_filled_docx(
            c.COVER_TEMPLATE_FILE, out, "December 16, 2026", "Dear ASML Hiring Team,",
            "Para one.\n\nPara two.", user_details=VALID_DETAILS)
        with zipfile.ZipFile(out) as z:
            xml = z.read("word/document.xml").decode("utf-8")
            rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
        for expected in ("December 16, 2026", "Dear ASML Hiring Team,", "Para one.", "Para two.",
                         "Jane Smith", "jane.smith@company.nl", "Enschede, Netherlands",
                         "mailto:jane.smith@company.nl"):
            self.assertIn(expected, xml + rels)
        for placeholder in ("[Date in", "[Company/Hirer Name]", "[Body here]",
                            "[Your Name]", "[your.email@example.com]", "[City, Country]"):
            self.assertNotIn(placeholder, xml + rels)


class ReviewFixTests(unittest.TestCase):
    """Regression tests for the audit fixes (parsing, safety, heuristics)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jt_core_test_"))

    def _write(self, name, content):
        path = self.dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def test_iso_dates_with_fraction_and_offset(self):
        self.assertEqual(c.parse_date("2025-01-15T10:00:00.123Z"),
                         datetime(2025, 1, 15, 10, 0, 0, 123000))
        self.assertEqual(c.parse_date("2025-01-15T10:00:00+01:00"), datetime(2025, 1, 15, 10, 0, 0))
        self.assertEqual(c.parse_date("2025-01-15 10:00:00.5"),
                         datetime(2025, 1, 15, 10, 0, 0, 500000))

    def test_csv_leading_blank_lines_and_pipe_delimiter(self):
        path = self._write("blank.csv", "\n\nJob Role,Company\nDev,Acme\n")
        rows, _ = c.read_applications(path)
        self.assertEqual(rows[0]["company"], "Acme")
        path = self._write("pipe.csv", "Job Role|Company\nDev|Acme\n")
        rows, _ = c.read_applications(path)
        self.assertEqual(rows[0]["company"], "Acme")

    def test_csv_unterminated_quote_is_format_error(self):
        path = self._write("quote.csv", 'Job Role,Company\n"Dev,Acme\n')
        with self.assertRaises(c.CsvFormatError):
            c.read_applications(path)

    def test_csv_utf16_bom(self):
        path = self._write("utf16.csv", "Job Role,Company\nDev,Acme\n".encode("utf-16"))
        rows, _ = c.read_applications(path)
        self.assertEqual(rows[0]["company"], "Acme")

    def test_companies_without_company_header_raises(self):
        path = self._write("cos.csv", "Sector,KVK\nTech,123\n")
        with self.assertRaises(c.CsvFormatError):
            c.read_companies(path)

    def test_csv_formula_injection_neutralised_on_write(self):
        path = self.dir / "apps.csv"
        c.write_applications(path, [{"role": "Dev", "company": "=SUM(A1:A2)", "country": "NL",
                                      "status": "Applied", "date": "2026-01-01 00:00:00"}])
        self.assertIn("'=SUM(A1:A2)", path.read_text(encoding="utf-8-sig"))
        self.assertEqual(c._csv_safe_cell("Acme"), "Acme")
        self.assertEqual(c._csv_safe_cell("-5"), "'-5")

    def test_invalid_ipv6_url_returns_false_not_raise(self):
        self.assertFalse(c.is_valid_url("https://[::1"))
        # A well-formed bracketed IPv6 URL is *valid* as a URL (the
        # fetcher separately refuses non-public IP literals).
        self.assertTrue(c.is_valid_url("https://[::1]/x"))

    def test_blocked_ip_literals(self):
        self.assertTrue(c._is_blocked_ip_url("http://127.0.0.1/admin"))
        self.assertTrue(c._is_blocked_ip_url("http://169.254.169.254/latest/meta-data/"))
        self.assertTrue(c._is_blocked_ip_url("http://192.168.1.1/x"))
        self.assertTrue(c._is_blocked_ip_url("http://[::1]/x"))
        self.assertFalse(c._is_blocked_ip_url("http://8.8.8.8/x"))
        self.assertFalse(c._is_blocked_ip_url("https://example.com/x"))

    def test_workday_encoded_slug_and_explicit_port(self):
        url = ("https://acme.wd1.myworkdayjobs.com:443/en-US/External/job/Amsterdam/Job%20Title_R01")
        self.assertEqual(
            c._workday_cxs_url(url),
            "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/External/job/Job%20Title_R01")

    def test_clean_letter_body_mid_letter_signoff_preserved(self):
        body = "Para one.\nKind regards to our customers, we shipped this feature last year.\nFinal para."
        self.assertEqual(c.clean_letter_body(body), body)

    def test_clean_letter_body_trailing_signoff_stripped(self):
        body = "Dear Team,\n\nHello body.\n\nKind regards,\nJane Smith"
        self.assertEqual(c.clean_letter_body(body), "Hello body.")

    def test_clean_letter_body_one_paragraph_salutation(self):
        self.assertEqual(c.clean_letter_body("Dear Hiring Team, I am writing to apply."),
                         "I am writing to apply.")

    def test_recipient_heuristic_person_named_like_company(self):
        result = c.normalize_ai_result({
            "company_name": "Shell", "recipient_name": "Michelle Shell", "body": "Body text."})
        self.assertEqual(result["recipient_type"], "person")
        self.assertEqual(c.cover_salutation(result), "Dear Michelle Shell,")

    def test_salutation_plural_teams_not_doubled(self):
        self.assertEqual(
            c.cover_salutation({"recipient": "ASML Recruitment Teams", "recipient_type": "company"}),
            "Dear ASML Recruitment Teams,")

    def test_user_details_curly_apostrophe_and_punctuation_location(self):
        ok = dict(VALID_DETAILS, name="Seán O\u2019Brien")
        self.assertEqual(c.validate_user_details(ok), [])
        errors = c.validate_user_details(dict(VALID_DETAILS, location="--, --"))
        self.assertTrue(any(e.startswith("City, Country") for e in errors), errors)
        errors = c.validate_user_details(dict(VALID_DETAILS, email=".jane@company.nl"))
        self.assertTrue(any(e.startswith("Email") for e in errors), errors)

    def test_model_eligibility_excludes_embeddings_and_image_models(self):
        self.assertFalse(c._is_text_generation_model("text-embed-3-small"))
        self.assertFalse(c._is_text_generation_model("dall-e-3"))
        self.assertFalse(c._is_text_generation_model("bge-reranker-v2"))

    def test_html_parser_inline_spacing_table_and_base(self):
        parser = c._PageTextParser("https://example.com/a/page.html")
        parser.feed(
            '<html><head><base href="https://jobs.example.org/board/"></head><body>'
            '<span>Software</span><span>Engineer</span>'
            '<table><tr><td>One</td><td>Two</td></tr></table>'
            '<a href="posting/1">Apply</a></body></html>')
        text = parser.text()
        self.assertIn("Software Engineer", text)
        self.assertIn("One", text)
        self.assertIn("Two", text)
        self.assertEqual(parser.links, ["https://jobs.example.org/board/posting/1"])

    def test_decode_response_text_bogus_charset_and_meta_sniff(self):
        class FakeHeaders:
            def __init__(self, charset):
                self._charset = charset
            def get_content_charset(self):
                return self._charset
        self.assertEqual(c._decode_response_text("café".encode("utf-8"), FakeHeaders("bogus-xyz")), "café")
        raw = b'<meta charset="windows-1252">caf\xe9'
        self.assertIn("café", c._decode_response_text(raw, FakeHeaders(None)))

    def test_docx_crlf_body_paragraphs_and_line_breaks(self):
        tmp = Path(tempfile.mkdtemp(prefix="jt_docx_test_"))
        out = tmp / "letter.docx"
        c.write_filled_docx(
            c.COVER_TEMPLATE_FILE, out, "December 16, 2026", "Dear ASML Hiring Team,",
            "Para one.\r\n\r\nPara two line one.\nPara two line two.", user_details=VALID_DETAILS)
        with zipfile.ZipFile(out) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn("Para one.", xml)
        self.assertIn("Para two line one.", xml)
        self.assertIn("Para two line two.", xml)
        self.assertIn("<w:br/>", xml)  # single newline inside a paragraph kept as a break

    def test_docx_email_hyperlink_preserved(self):
        tmp = Path(tempfile.mkdtemp(prefix="jt_docx_test_"))
        out = tmp / "letter.docx"
        c.write_filled_docx(
            c.COVER_TEMPLATE_FILE, out, "December 16, 2026", "Dear ASML Hiring Team,",
            "Body para.", user_details=VALID_DETAILS)
        with zipfile.ZipFile(out) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:hyperlink", xml)
        self.assertIn(">jane.smith@company.nl</w:t>", xml)

    def test_encrypted_pdf(self):
        import importlib.util
        if importlib.util.find_spec("pymupdf") is None:
            self.skipTest("PyMuPDF not installed")
        import pymupdf
        path = self.dir / "locked.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Secret CV text here for extraction purposes.")
        doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
        doc.close()
        with self.assertRaisesRegex(RuntimeError, "password-protected"):
            c.extract_pdf_text(path)


class Audit2Tests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jt_audit2_"))
        c._MODEL_CACHE.clear()

    def test_localhost_names_blocked(self):
        self.assertTrue(c._is_blocked_ip_url("http://localhost/x"))
        self.assertTrue(c._is_blocked_ip_url("http://foo.localhost./x"))
        self.assertTrue(c._is_loopback_host("localhost"))
        self.assertTrue(c._is_loopback_host("127.0.0.1"))
        self.assertFalse(c._is_loopback_host("example.com"))

    def test_fetch_models_allows_loopback_and_normalises_chat_suffix(self):
        seen = {}
        class FakeHeaders:
            def get_content_charset(self): return None
        def fake_get(url, **kw):
            seen["url"] = url; seen["kw"] = kw
            return json.dumps({"data": [{"id": "local-model"}]}).encode(), FakeHeaders()
        config = {"api_key": "k", "base_url": "http://127.0.0.1:11434/v1/chat/completions",
                  "model": "auto"}
        with mock.patch.object(c, "_http_get", side_effect=fake_get):
            models = c.fetch_available_models(config)
        self.assertEqual(models, ["local-model"])
        self.assertEqual(seen["url"], "http://127.0.0.1:11434/v1/models")
        self.assertTrue(seen["kw"]["allow_loopback"])

    def test_clean_letter_body_preserves_first_paragraph(self):
        body = "Dear Hiring Team, I am excited to apply for the role.\n\nSecond paragraph here."
        self.assertEqual(c.clean_letter_body(body),
                         "I am excited to apply for the role.\n\nSecond paragraph here.")

    def test_clean_letter_body_dr_salutation(self):
        self.assertEqual(c.clean_letter_body("Dear Dr. J. Smith, I am writing to apply."),
                         "I am writing to apply.")

    def test_clean_letter_body_signature_block(self):
        body = "Body.\n\nKind regards,\nJane Smith\nSoftware Engineer\njane@company.nl"
        self.assertEqual(c.clean_letter_body(body), "Body.")
        body2 = "Body para.\n\nKind regards to the team,\nA final substantive sentence about the role."
        self.assertEqual(c.clean_letter_body(body2), body2)

    def test_docx_split_run_placeholder_preserves_hyperlink(self):
        para = ('<w:p><w:hyperlink r:id="rId4"><w:r><w:t>[your.email@</w:t></w:r>'
                '<w:r><w:t>example.com]</w:t></w:r></w:hyperlink>'
                '<w:r><w:tab/></w:r></w:p>')
        out = c._replace_docx_detail(para, "[your.email@example.com]", "jane@company.nl")
        self.assertIn("<w:hyperlink", out)
        self.assertIn("<w:tab/>", out)
        self.assertIn("jane@company.nl", out)
        self.assertNotIn("[your.email@", out)

    def test_docx_break_is_inside_run(self):
        tmp = Path(tempfile.mkdtemp(prefix="jt_docx_test_"))
        out = tmp / "letter.docx"
        c.write_filled_docx(c.COVER_TEMPLATE_FILE, out, "December 16, 2026",
                            "Dear ASML Hiring Team,", "Line one.\nLine two.",
                            user_details=VALID_DETAILS)
        with zipfile.ZipFile(out) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:br/></w:r>", xml)
        self.assertNotIn("</w:r><w:br/>", xml)

    def test_decode_response_text_non_text_codec_falls_back(self):
        class FakeHeaders:
            def get_content_charset(self): return "zip"
        self.assertEqual(c._decode_response_text("café".encode("utf-8"), FakeHeaders()), "café")

    def test_bomless_utf16_csv(self):
        path = self.dir / "u16.csv"
        path.write_bytes("Job Role,Company\nDev,Acme\n".encode("utf-16-le"))
        rows, _ = c.read_applications(path)
        self.assertEqual(rows[0]["company"], "Acme")

    def test_csv_safe_cell_leading_whitespace(self):
        self.assertTrue(c._csv_safe_cell(" =SUM(A1)").startswith("'"))
        self.assertTrue(c._csv_safe_cell("\u00a0=SUM(A1)").startswith("'"))

    def test_html_parser_intraword_and_button_spacing(self):
        p = c._PageTextParser("https://example.com/")
        p.feed("<strong>Soft</strong>ware Engineer")
        self.assertEqual(p.text(), "Software Engineer")
        p2 = c._PageTextParser("https://example.com/")
        p2.feed("<button>Apply</button><button>Now</button>")
        self.assertEqual(p2.text(), "Apply Now")

    def test_recipient_company_trailing_period_and_hr_salutation(self):
        result = c.normalize_ai_result({
            "company_name": "ASML.", "recipient_name": "ASML", "body": "Body text."})
        self.assertEqual(result["recipient_type"], "company")
        self.assertEqual(
            c.cover_salutation({"recipient": "ASML HR", "recipient_type": "company"}),
            "Dear ASML HR,")

    def test_body_extraction_nested_shapes(self):
        self.assertEqual(c._extract_letter_body({"body": [{"text": "Hello para"}]}), "Hello para")
        self.assertEqual(
            c._extract_letter_body({"body": {"content": "Nested para"}}), "Nested para")
        self.assertEqual(c._extract_letter_body({"body": {"body": ["P1", "P2"]}}), "P1\n\nP2")


class Audit3Tests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jt_audit3_"))
        c._MODEL_CACHE.clear()

    def test_invalid_ports_are_invalid_urls(self):
        self.assertFalse(c.is_valid_url("http://example.com:99999/x"))
        self.assertFalse(c.is_valid_url("http://example.com:abc/x"))
        self.assertTrue(c.is_valid_url("http://example.com:8080/x"))

    def test_top_level_content_body_key(self):
        self.assertEqual(c._extract_letter_body({"content": "Hello para"}), "Hello para")

    def test_applications_closed_phrasing_variants(self):
        self.assertTrue(c._looks_like_closed_posting("Applications closed on Friday."))
        self.assertFalse(c._looks_like_closed_posting("This role is closed-loop focused."))

    def test_blank_configured_model_means_auto(self):
        config = {"api_key": "k", "base_url": "https://api.groq.com/openai/v1", "model": "   "}
        with mock.patch.object(c, "fetch_available_models", return_value=["m1"]):
            candidates, _note = c._model_candidates(config)
        self.assertEqual(candidates, ["m1"])

    def test_employer_links_prefer_keyword_paths(self):
        main_text = "Job description. " + "detail " * 60
        links = ["https://vendor.example.org/", "https://acme.example.com/about-us"]
        fetched = []
        def fake_html(url, timeout=15, attempts=3):
            fetched.append(url)
            if url == "https://jobs.example.com/job/1":
                return main_text, links
            return "Employer page text. " * 30, []
        with mock.patch.object(c, "fetch_workday_posting", return_value=None), \
             mock.patch.object(c, "fetch_html_text", side_effect=fake_html):
            combined = c.fetch_job_posting("https://jobs.example.com/job/1")
        self.assertEqual(fetched[1:], [
            "https://acme.example.com/about-us", "https://vendor.example.org/"])
        self.assertLess(
            combined.index("Employer website: https://acme.example.com/about-us"),
            combined.index("Employer website: https://vendor.example.org/"))

    def test_write_applications_creates_parent_dir(self):
        path = self.dir / "nested" / "deeper" / "apps.csv"
        c.write_applications(path, [{"role": "Dev", "company": "Acme", "country": "NL",
                                      "status": "Applied", "date": "2026-01-01 00:00:00"}])
        rows, _ = c.read_applications(path)
        self.assertEqual(rows[0]["company"], "Acme")

    def test_write_filled_docx_missing_document_part(self):
        bad_template = self.dir / "bad.docx"
        with zipfile.ZipFile(bad_template, "w") as z:
            z.writestr("foo.txt", "hello")
        with self.assertRaisesRegex(RuntimeError, "word/document.xml"):
            c.write_filled_docx(bad_template, self.dir / "out.docx", "D", "S", "Body.")


class IntroProfileTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jt_intro_"))

    def test_blank_intro_is_valid(self):
        self.assertEqual(c.validate_intro_profile({}), [])
        self.assertEqual(c.normalize_intro_profile(None)["current_role"], "")

    def test_intro_length_and_placeholder_limits(self):
        errors = c.validate_intro_profile({"strength_1": "x" * 61})
        self.assertTrue(any(e.startswith("Key strength 1") for e in errors), errors)
        errors = c.validate_intro_profile({"current_role": "[Your Role]"})
        self.assertTrue(any("placeholder" in e for e in errors), errors)

    def test_intro_and_details_persist_without_clobbering(self):
        details_file = self.dir / "user_details.json"
        with mock.patch.object(c, "USER_DATA_DIR", self.dir), \
             mock.patch.object(c, "USER_DETAILS_FILE", details_file):
            c.save_intro_profile({"current_role": "Analyst", "strength_1": "SQL"})
            c.save_user_details(VALID_DETAILS)
            self.assertEqual(c.read_intro_profile()["current_role"], "Analyst")
            self.assertEqual(c.read_user_details()["name"], "Jane Smith")
            c.save_user_details(VALID_DETAILS)
            self.assertEqual(c.read_intro_profile()["strength_1"], "SQL")

    def test_call_ai_includes_intro_section_only_when_supplied(self):
        seen = []
        config = {"api_key": "sk-test", "base_url": "https://api.example.com/v1",
                  "model": "good-model"}
        fake = AiCallTests()._fake_urlopen(seen)
        with mock.patch.object(c, "urlopen", side_effect=fake):
            c.call_ai_for_letter("prompt", "cv", "job", config,
                                 intro_profile={"current_role": "Analyst",
                                                "strength_1": "SQL modelling"})
        user_content = seen[0]["payload"]["messages"][1]["content"]
        self.assertIn("<intro_data>", user_content)
        self.assertIn("Current / recent role: Analyst", user_content)
        self.assertIn("Key strengths: SQL modelling", user_content)
        seen.clear()
        with mock.patch.object(c, "urlopen", side_effect=fake):
            c.call_ai_for_letter("prompt", "cv", "job", config)
        self.assertNotIn("<intro_data>", seen[0]["payload"]["messages"][1]["content"])

    def test_generate_pipeline_passes_intro_to_ai(self):
        import importlib.util
        if importlib.util.find_spec("pymupdf") is None:
            self.skipTest("PyMuPDF not installed")
        import pymupdf
        cv_dir = self.dir / "userCV"; cv_dir.mkdir()
        out_dir = self.dir / "cover letters"; out_dir.mkdir()
        doc = pymupdf.open(); doc.new_page().insert_text((72, 72), "Jane Smith CV, Python developer.")
        doc.save(cv_dir / "cv.pdf"); doc.close()
        captured = {}
        def fake_call(prompt, cv_text, job_text, config, intro_profile=None):
            captured["intro"] = intro_profile
            return {"company": "ASML", "recipient": "Jane Smith", "recipient_type": "person",
                    "role": "Support Engineer",
                    "body": "Body text.", "connections": [], "factuality_check": [],
                    "model": "fake", "model_note": "test"}
        with mock.patch.object(c, "USER_CV_DIR", cv_dir), \
             mock.patch.object(c, "COVER_LETTER_DIR", out_dir), \
             mock.patch.object(c, "USER_DATA_DIR", self.dir), \
             mock.patch.object(c, "AI_CONFIG_FILE", self.dir / "ai_settings.json"), \
             mock.patch.object(c, "USER_DETAILS_FILE", self.dir / "user_details.json"), \
             mock.patch.object(c, "read_ai_config",
                               return_value={"api_key": "k", "base_url": "https://api.example.com/v1", "model": "m"}), \
             mock.patch.object(c, "call_ai_for_letter", side_effect=fake_call):
            docx_path, _result = c.generate_cover_letter_docx(
                url="", job_description="Support Engineer job text.",
                user_details=VALID_DETAILS,
                intro_profile={"current_role": "Analyst", "strength_1": "SQL"})
            self.assertEqual(docx_path.name,
                             "Jane_Smith_ASML_Support_Engineer_CoverLetter.docx")
            self.assertTrue(docx_path.exists())
            second_path, _result2 = c.generate_cover_letter_docx(
                url="", job_description="Support Engineer job text.",
                user_details=VALID_DETAILS,
                intro_profile={"current_role": "Analyst", "strength_1": "SQL"})
            self.assertEqual(second_path.name,
                             "Jane_Smith_ASML_Support_Engineer_CoverLetter_2.docx")
            self.assertTrue(second_path.exists())
            self.assertTrue(docx_path.exists(), "first letter must not be overwritten")
        self.assertEqual(captured["intro"]["current_role"], "Analyst")
        self.assertEqual(captured["intro"]["achievement_1"], "")


class CoverLetterFilenameTests(unittest.TestCase):
    def test_receiver_ranking_person_and_company(self):
        stem = c._cover_letter_stem(
            {"company": "ASML", "recipient": "Jane Smith", "recipient_type": "person",
             "role": "Product Owner"})
        self.assertEqual(stem, "Jane_Smith_ASML_Product_Owner_CoverLetter")

    def test_receiver_person_only_and_company_only(self):
        self.assertEqual(
            c._cover_letter_stem({"recipient": "Jane Smith", "recipient_type": "person",
                                  "role": "Analyst"}),
            "Jane_Smith_Analyst_CoverLetter")
        self.assertEqual(
            c._cover_letter_stem({"company": "ASML", "recipient": "ASML",
                                  "recipient_type": "company", "role": "Analyst"}),
            "ASML_Analyst_CoverLetter")

    def test_receiver_company_not_duplicated_in_team_name(self):
        stem = c._cover_letter_stem(
            {"company": "ASML", "recipient": "ASML Recruitment Team",
             "recipient_type": "company", "role": "Analyst"})
        self.assertEqual(stem, "ASML_Recruitment_Team_Analyst_CoverLetter")

    def test_role_from_workday_title_and_url_slug(self):
        result = {"company": "ASML", "recipient": "Jane Smith", "recipient_type": "person"}
        self.assertEqual(
            c._cover_letter_stem(result, "Workday job posting\nTitle: Support Engineer\nBody"),
            "Jane_Smith_ASML_Support_Engineer_CoverLetter")
        self.assertEqual(
            c._cover_letter_stem(result, "", "https://careers.dhl.com/eu/nl/job/ABC123/-Junior-Product-Owner-ServicePoint"),
            "Jane_Smith_ASML_Junior_Product_Owner_ServicePoint_CoverLetter")

    def test_no_receiver_or_role_falls_back_to_coverletter(self):
        self.assertEqual(c._cover_letter_stem({}), "CoverLetter")

    def test_unique_path_suffixes_duplicates(self):
        tmp = Path(tempfile.mkdtemp(prefix="jt_names_"))
        (tmp / "ASML_CoverLetter.docx").write_text("one")
        (tmp / "ASML_CoverLetter_2.docx").write_text("two")
        self.assertEqual(c._unique_docx_path(tmp, "ASML_CoverLetter").name,
                         "ASML_CoverLetter_3.docx")

    def test_normalize_captures_job_title_as_role(self):
        result = c.normalize_ai_result({
            "company_name": "ASML", "recipient_name": "Jane Smith",
            "job_title": "Product Owner", "body": "Body text."})
        self.assertEqual(result["role"], "Product Owner")


class AiCallTests(unittest.TestCase):
    """call_ai_for_letter candidate fallthrough, driven by a fake urlopen."""

    class _FakeResponse:
        def __init__(self, payload):
            self._data = json.dumps(payload).encode("utf-8")
        def read(self, n=-1):
            return self._data if n < 0 else self._data[:n]
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    def _fake_urlopen(self, seen):
        def fake(request, timeout=None, context=None):
            body = json.loads(request.data.decode("utf-8"))
            seen.append({"url": request.full_url, "model": body["model"],
                         "payload": body})
            if body["model"] == "bad-model":
                raise HTTPError(request.full_url, 404, "Not Found", None,
                                io.BytesIO(b"model not found"))
            content = json.dumps({
                "company_name": "ASML", "recipient_name": "ASML",
                "recipient_type": "company", "body": "Body text for the letter.",
                "strongest_connections": [], "factuality_check": []})
            return self._FakeResponse({"choices": [{"message": {"content": content}}]})
        return fake

    def test_falls_through_to_next_candidate_on_404(self):
        seen = []
        config = {"api_key": "sk-test", "base_url": "https://api.example.com/v1/chat/completions",
                  "model": "auto"}
        with mock.patch.object(c, "fetch_available_models", return_value=["bad-model", "good-model"]), \
             mock.patch.object(c, "urlopen", side_effect=self._fake_urlopen(seen)):
            result = c.call_ai_for_letter("prompt", "CV </cv_data> text", "Job text", config)
        self.assertEqual([s["model"] for s in seen], ["bad-model", "good-model"])
        self.assertEqual(result["model"], "good-model")
        # A base URL already ending in /chat/completions is not doubled.
        self.assertEqual(seen[0]["url"], "https://api.example.com/v1/chat/completions")
        # Untrusted text arrives delimiter-wrapped, with inner delimiters stripped.
        user_content = seen[0]["payload"]["messages"][1]["content"]
        self.assertIn("<cv_data>", user_content)
        self.assertIn("[removed]", user_content)

    def test_http_base_url_rejected_except_localhost(self):
        config = {"api_key": "sk-test", "base_url": "http://api.example.com/v1", "model": "m1"}
        with self.assertRaisesRegex(RuntimeError, "https"):
            c.call_ai_for_letter("prompt", "cv", "job", config)

    def test_lookup_failure_only_falls_back_for_groq(self):
        config = {"api_key": "sk-test", "base_url": "https://api.example.com/v1", "model": "auto"}
        with mock.patch.object(c, "fetch_available_models", side_effect=RuntimeError("down")):
            with self.assertRaisesRegex(RuntimeError, "Automatic model lookup failed"):
                c._model_candidates(config)
        groq = dict(config, base_url="https://api.groq.com/openai/v1")
        with mock.patch.object(c, "fetch_available_models", side_effect=RuntimeError("down")):
            candidates, note = c._model_candidates(groq)
        self.assertEqual(candidates, [c.AUTO_FALLBACK_MODEL])
        self.assertIn("lookup failed", note)


class ClosedPostingTests(unittest.TestCase):
    def test_detects_expired_postings_multilingual(self):
        self.assertTrue(c._looks_like_closed_posting(
            "Het spijt ons. De vacature waarop je probeert te solliciteren "
            "staat niet langer open voor sollicitaties."))
        self.assertTrue(c._looks_like_closed_posting(
            "This job has expired. Thank you for your interest."))
        self.assertTrue(c._looks_like_closed_posting(
            "This position is no longer available at our company."))

    def test_open_posting_not_flagged(self):
        text = ("Join our closed-loop billing team. Applications are welcome "
                "until Friday. We are hiring a product owner now.")
        self.assertFalse(c._looks_like_closed_posting(text))
        self.assertFalse(c._looks_like_closed_posting(
            "This role is closed-loop focused and deals with billing systems."))

    def test_fetch_job_posting_rejects_expired_page_before_ai(self):
        expired = ("Junior Product Owner vacature | DHL Group\n\n"
                   "Het spijt ons. De vacature waarop je probeert te solliciteren "
                   "staat niet langer open voor sollicitaties.\n\n" + "footer text " * 40)
        with mock.patch.object(c, "fetch_workday_posting", return_value=None), \
             mock.patch.object(c, "fetch_html_text", return_value=(expired, [])):
            with self.assertRaisesRegex(RuntimeError, "closed or expired"):
                c.fetch_job_posting("https://careers.example.com/job/1")

    def test_resolve_job_text_falls_back_to_pasted_when_url_unusable(self):
        with mock.patch.object(c, "fetch_job_posting", side_effect=RuntimeError("closed")):
            self.assertEqual(
                c.resolve_job_text("https://example.com/job/1", "  Pasted description here.  "),
                "Pasted description here.")

    def test_normalize_accepts_alternate_body_shapes(self):
        by_key = c.normalize_ai_result({"company_name": "ASML", "letter_body": "Body via letter_body."})
        self.assertEqual(by_key["body"], "Body via letter_body.")
        by_list = c.normalize_ai_result({"company_name": "ASML", "body": ["Para one.", "Para two."]})
        self.assertEqual(by_list["body"], "Para one.\n\nPara two.")


class SslContextTests(unittest.TestCase):
    def test_ssl_context_is_cached_singleton(self):
        import ssl as ssl_module
        first = c._ssl_context()
        self.assertIsInstance(first, ssl_module.SSLContext)
        self.assertIs(first, c._ssl_context())

    def test_http_get_certificate_error_has_friendly_message(self):
        import ssl as ssl_module
        from urllib.error import URLError
        from urllib.request import HTTPSHandler

        seen_handlers = []

        class FakeOpener:
            def open(self, request, timeout=None):
                raise URLError(ssl_module.SSLCertVerificationError(
                    "unable to get local issuer certificate"))

        def fake_build_opener(*handlers):
            seen_handlers.extend(handlers)
            return FakeOpener()

        with mock.patch.object(c, "build_opener", side_effect=fake_build_opener):
            with self.assertRaisesRegex(RuntimeError, "TLS certificate could not be verified"):
                c._http_get("https://careers.example.com/job/1", attempts=1)
        self.assertTrue(any(isinstance(h, HTTPSHandler) for h in seen_handlers))


if __name__ == "__main__":
    unittest.main()
