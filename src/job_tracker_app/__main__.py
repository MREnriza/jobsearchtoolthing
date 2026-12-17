"""Entry point for ``python -m job_tracker_app`` and the PyInstaller exe.

Delegates straight to ``main.main``; kept separate so both the module
runner and the frozen executable share one obvious entry file.
"""

from job_tracker_app.main import main


if __name__ == "__main__":
    main()
