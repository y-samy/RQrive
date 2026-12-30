"""Application paths and package resource locations.

All mutable application state lives under a single per-user directory:

* Windows: ``%APPDATA%\\RQrive``
* Other platforms (development fallback): ``~/.config/RQrive``
* Override (tests / portable use): ``RQRIVE_HOME``
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "RQrive"
APP_ID = "rqrive"


@dataclass(frozen=True)
class AppPaths:
    home: Path

    @classmethod
    def resolve(cls, home: str | os.PathLike[str] | None = None) -> "AppPaths":
        if home is not None:
            return cls(Path(home).expanduser().resolve())
        env_home = os.environ.get("RQRIVE_HOME")
        if env_home:
            return cls(Path(env_home).expanduser().resolve())
        if sys.platform == "win32":
            base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        else:
            base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        return cls((Path(base) / APP_NAME).resolve())

    def ensure(self) -> "AppPaths":
        self.home.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        return self

    @property
    def settings_file(self) -> Path:
        return self.home / "settings.json"

    @property
    def accounts_file(self) -> Path:
        return self.home / "accounts.json"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "rqrive.log"

    @property
    def dpapi_fallback_file(self) -> Path:
        """Encrypted-at-rest fallback when Credential Manager is unusable."""
        return self.home / "credentials.dpapi"

    @property
    def web_profiles_dir(self) -> Path:
        """Root directory for per-account persistent QtWebEngine sessions."""
        return self.home / "web_profiles"

    def web_profile_path(self, account_id: str) -> Path:
        """Return the isolated WebEngine storage directory for ``account_id``."""
        safe = "".join(ch for ch in str(account_id or "") if ch.isalnum() or ch in ("_", "-"))
        return self.web_profiles_dir / (safe or "default")

    @property
    def default_download_dir(self) -> str:
        return str((Path.home() / "Downloads").resolve())

    @staticmethod
    def package_dir() -> Path:
        """Directory containing the ``RQrive`` package (works frozen too)."""
        candidates: list[Path] = []
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / "RQrive")  # type: ignore[attr-defined]
        # PyInstaller onedir, Nuitka standalone and onefile all put bundled
        # data next to the executable or inside the extraction directory.
        try:
            exe_dir = Path(sys.executable).resolve().parent
            candidates.append(exe_dir / "RQrive")
            candidates.append(exe_dir)
        except (OSError, RuntimeError):
            pass
        for candidate in candidates:
            if (candidate / "ui" / "qml" / "Main.qml").is_file():
                return candidate
        return Path(__file__).resolve().parent

    @classmethod
    def qml_dir(cls) -> Path:
        return cls.package_dir() / "ui" / "qml"

    @classmethod
    def themes_dir(cls) -> Path:
        return cls.package_dir() / "ui" / "themes"
