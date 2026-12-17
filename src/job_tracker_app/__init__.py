"""Job Tracker desktop app (Python/Tkinter, Windows).

Run with ``python -m job_tracker_app`` (or double-click the built
``job_tracker_app.exe``). Three tabs share the non-GUI core in
``app_core`` (paths, CSV data, HTTP, AI, DOCX):

- ``job_tracker_tab`` — application tracking table.
- ``companies_tab`` — Dutch company index; cards open a Google search.
- ``cover_letter_tab`` — AI cover-letter generation pipeline UI.

An Android (PWA/APK) version of the same app lives in ``android-app/``
and mirrors ``app_core`` in ``www/core.js``. See the root ``README.md``
for usage, data locations, and how the platforms stay in sync.
"""

# Single app version, kept in sync with version_info.txt (exe metadata),
# android-app/package.json and android-app/android/app/build.gradle.
__version__ = "1.3.0"
