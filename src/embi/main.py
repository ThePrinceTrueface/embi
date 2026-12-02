"""Executable entry point for the Embi CLI."""

import os
import sys

from embi.cli.app import app


def _configure_frozen_path() -> None:
    """Ensure PyInstaller's extracted bundle directory is on PATH for bundled tools."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            current_path = os.environ.get("PATH", "")
            os.environ["PATH"] = (
                f"{meipass}{os.pathsep}{current_path}" if current_path else str(meipass)
            )


def main() -> None:
    """Configure runtime environment and run the CLI application."""
    _configure_frozen_path()
    app()


if __name__ == "__main__":
    main()
