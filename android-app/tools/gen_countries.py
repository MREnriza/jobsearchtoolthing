"""Generate www/countries.js from the desktop app's COUNTRIES data.

Reads ``COUNTRIES`` and ``_ALIAS_SOURCE`` from
``src/job_tracker_app/app_core.py`` (the single source of truth) and
writes ``android-app/www/countries.js``. Re-run after editing the
desktop country list:  ``py android-app/tools/gen_countries.py``
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from job_tracker_app.app_core import COUNTRIES, _ALIAS_SOURCE  # noqa: E402

data = {"COUNTRIES": COUNTRIES, "COUNTRY_ALIASES_RAW": _ALIAS_SOURCE}
js = (
    "/* GENERATED FILE - do not edit by hand.\n"
    "   Source: src/job_tracker_app/app_core.py (COUNTRIES, _ALIAS_SOURCE)\n"
    "   Regenerate with: py android-app/tools/gen_countries.py */\n"
    "const JT_COUNTRIES_DATA = "
    + json.dumps(data, ensure_ascii=False, indent=1)
    + ";\n"
    'if (typeof module !== "undefined" && module.exports) { module.exports = JT_COUNTRIES_DATA; }\n'
    "else { window.JT_COUNTRIES_DATA = JT_COUNTRIES_DATA; }\n"
)
out = ROOT / "android-app" / "www" / "countries.js"
out.write_text(js, encoding="utf-8")
print(f"wrote {out} ({len(COUNTRIES)} countries)")
