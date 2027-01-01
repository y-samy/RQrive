"""Argument-driven RQrive CLI entry point."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any

from .auth.credentials import (
    CredentialVault,
    DpapiFileBackend,
    FallbackCredentialBackend,
    KeyringCredentialBackend,
    MemoryCredentialBackend,
)
from .auth.errors import AuthError, CredentialError
from .auth.gpsoauth_client import GpsoauthClient, MasterTokenResult
from .auth.service import AuthService
from .downloads.manager import DownloadManager, ManagerOptions
from .drive.client import DriveClient
from .paths import AppPaths
from .storage.metadata import MetadataStore
from .taskbar import create_cli_taskbar, resolve_cli_state


class ProtectedFileBackend:
    """Explicit per-user protected file backend for non-Windows platforms."""

    name = "Protected token file (user-only permissions)"

    def __init__(self, path: Path):
        self.path = path

    def available(self) -> bool:
        return True

    def _items(self) -> dict[str, str]:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        items = doc.get("items", {}) if isinstance(doc, dict) else {}
        return {str(k): str(v) for k, v in items.items()} if isinstance(items, dict) else {}

    def get(self, key: str) -> str | None:
        return self._items().get(key)

    def set(self, key: str, secret: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        items = self._items()
        items[key] = secret
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")
        if os.name != "nt":
            os.chmod(temp, 0o600)
        temp.replace(self.path)
        if os.name != "nt":
            os.chmod(self.path, 0o600)

    def delete(self, key: str) -> None:
        items = self._items()
        items.pop(key, None)
        if self.path.exists():
            self.path.unlink()
        if items:
            self.set_many(items)

    def set_many(self, items: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")
        if os.name != "nt":
            os.chmod(self.path, 0o600)


class ReadPriorityBackend:
    """Read CI/Colab and existing stores in priority order; write explicitly."""

    name = "Automatic credential sources"

    def __init__(self, paths: AppPaths, store_mode: str):
        self.keyring = KeyringCredentialBackend()
        self.file = DpapiFileBackend(paths.dpapi_fallback_file) if sys.platform == "win32" else ProtectedFileBackend(paths.home / "credentials.json")
        self.store_mode = store_mode
        self._colab = None
        self._ephemeral: dict[str, str] = {}

    def available(self) -> bool:
        if self.store_mode == "none":
            return False
        return bool(os.environ.get("RQRIVE_MASTER_TOKEN")) or self.keyring.available() or (self.file.available() and self.file.path.exists())

    def can_store(self) -> bool:
        return self.keyring.available() or self.store_mode == "protected-file"

    def get(self, key: str) -> str | None:
        if key in self._ephemeral:
            return self._ephemeral[key]
        if self.store_mode == "none":
            return None
        injected = os.environ.get("RQRIVE_MASTER_TOKEN", "").strip()
        if injected:
            return injected
        if self._colab is None:
            try:
                from google.colab import userdata
                self._colab = userdata
            except Exception:
                self._colab = False
        if self._colab:
            try:
                value = self._colab.get("RQRIVE_MASTER_TOKEN")
                if value:
                    return str(value).strip()
            except Exception:
                pass
        for backend in (self.keyring, self.file):
            if backend.available():
                try:
                    value = backend.get(key)
                    if value:
                        return value
                except Exception:
                    continue
        return None

    def set(self, key: str, secret: str) -> None:
        if self.store_mode == "none":
            self._ephemeral[key] = secret
            return
        if self.store_mode == "keyring" and not self.keyring.available():
            raise CredentialError("The OS keyring was explicitly selected but is unavailable.")
        if self.keyring.available():
            try:
                self.keyring.set(key, secret)
                return
            except Exception:
                if self.store_mode != "protected-file":
                    raise
        if self.store_mode == "protected-file":
            self.file.set(key, secret)
            return
        raise CredentialError("No writable credential backend. Use --credential-backend protected-file, configure an OS keyring, or use --print-master-token.")

    def delete(self, key: str) -> None:
        for backend in (self.keyring, self.file):
            try:
                if backend.available():
                    backend.delete(key)
            except Exception:
                pass


def _token_arg(parser: argparse.ArgumentParser, kind: str) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(f"--{kind}-token")
    group.add_argument(f"--{kind}-token-stdin", action="store_true")


def _read_secret(args: argparse.Namespace, kind: str) -> str | None:
    value = getattr(args, f"{kind}_token", None)
    if value:
        return value.strip()
    if getattr(args, f"{kind}_token_stdin", False):
        return sys.stdin.readline().strip()
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rqrive-cli", description="Download read-only Google Drive files using RQrive's Android capability.")
    parser.add_argument("--credential-backend", choices=("auto", "keyring", "protected-file", "none"), default="auto")
    sub = parser.add_subparsers(dest="command", required=True)
    accounts = sub.add_parser("accounts", help="List or configure locally known accounts")
    account_actions = accounts.add_subparsers(dest="accounts_action", required=True)
    account_actions.add_parser("list", help="List locally known account email addresses")
    set_default = account_actions.add_parser("set-default", help="Set the default account by email")
    set_default.add_argument("--email", required=True)
    auth = sub.add_parser("auth", help="Exchange or store an Android master token")
    auth_sub = auth.add_subparsers(dest="auth_action", required=True)
    exchange = auth_sub.add_parser("exchange", help="Exchange a Google OAuth token")
    _token_arg(exchange, "oauth")
    output = exchange.add_mutually_exclusive_group(required=True)
    output.add_argument("--store-master-token", action="store_true")
    output.add_argument("--print-master-token", action="store_true")
    master = auth_sub.add_parser("store-master", help="Store a supplied Android master token")
    _token_arg(master, "master")
    master.add_argument("--email", required=True)
    download = sub.add_parser("download", help="Download a Drive URL")
    download.add_argument("--url", required=True)
    download.add_argument("--output-dir", required=True)
    download.add_argument("--email", required=True, help="Account email (see `accounts list`)")
    _token_arg(download, "oauth")
    _token_arg(download, "master")
    master_output = download.add_mutually_exclusive_group()
    master_output.add_argument("--store-master-token", action="store_true")
    master_output.add_argument("--print-master-token", action="store_true")
    download.add_argument("--file-dedup", choices=("copy", "shortcut", "hardlink"), default="copy")
    download.add_argument("--folder-dedup", choices=("no_recursion", "shortcut"), default="no_recursion")
    download.add_argument("--drive-file-shortcuts", choices=("follow", "as_url", "ignore"), default="follow")
    download.add_argument("--drive-folder-shortcuts", choices=("follow", "as_url", "ignore"), default="follow")
    return parser


def _runtime(paths: AppPaths, store_mode: str):
    paths.ensure()
    backend = ReadPriorityBackend(paths, store_mode)
    vault = CredentialVault(backend)
    oauth = GpsoauthClient()
    auth = AuthService(MetadataStore(paths.accounts_file), vault, oauth)
    return backend, vault, oauth, auth


def _account_for_email(auth: AuthService, email: str):
    return next((a for a in auth.accounts() if a.email.lower() == email.lower()), None)


class _OneRunAuth:
    """Mint Drive access tokens from a CLI-supplied master token in memory."""

    def __init__(self, oauth: GpsoauthClient, email: str, master: str, android_id: str):
        self.oauth = oauth
        self.email = email
        self.master = master
        self.android_id = android_id

    def get_access_token(self, _account_id: str, force_refresh: bool = False) -> str:
        del force_refresh
        return self.oauth.perform_oauth(self.email, self.master, self.android_id).token


def _exchange(oauth: GpsoauthClient, token: str, android_id: str = "") -> MasterTokenResult:
    if not android_id:
        android_id = __import__("secrets").token_hex(8).upper()
    return oauth.exchange_token(token, android_id)


def _store_master(auth: AuthService, email: str, token: str, android_id: str = "") -> str:
    record = auth.import_master_token(email, token, android_id=android_id)
    return record.email


def _validate_master(oauth: GpsoauthClient, email: str, token: str, android_id: str = "") -> str:
    """Validate a supplied master token before persisting it."""
    android_id = android_id or secrets.token_hex(8).upper()
    oauth.perform_oauth(email, token, android_id)
    return android_id


def _download(args: argparse.Namespace, paths: AppPaths, backend: ReadPriorityBackend, vault: CredentialVault, oauth: GpsoauthClient, auth: AuthService) -> int:
    email = args.email.strip()
    if (args.oauth_token or args.oauth_token_stdin) and (args.master_token or args.master_token_stdin):
        raise AuthError("Choose either --oauth-token or --master-token, not both.")
    oauth_token = _read_secret(args, "oauth")
    master_token = _read_secret(args, "master")
    if (args.store_master_token or args.print_master_token) and not (oauth_token or master_token):
        raise AuthError("Token storage/output flags require --oauth-token or --master-token.")
    account = _account_for_email(auth, email)
    if oauth_token:
        if args.store_master_token:
            if not backend.can_store():
                raise AuthError("No writable credential backend. Select --credential-backend protected-file, configure an OS keyring, or use --print-master-token. OAuth token was not exchanged.")
            account = auth.exchange_oauth_token(oauth_token)
        else:
            exchange = _exchange(oauth, oauth_token, account.android_id if account else "")
            master_token, email = exchange.master_token, exchange.email
            if args.print_master_token:
                print(master_token)
    elif master_token:
        if args.store_master_token:
            if backend.can_store():
                android_id = _validate_master(oauth, email, master_token, account.android_id if account else "")
                _store_master(auth, email, master_token, android_id)
                account = _account_for_email(auth, email)
            else:
                print("warning: no writable backend; using supplied master token for this run only", file=sys.stderr)
                account = _account_for_email(auth, email)
                if account is not None:
                    vault.store_master_token(account.id, master_token)
                args.store_master_token = False
        elif args.print_master_token:
            print(master_token)

    if account is None and not master_token:
        raise AuthError(f"No stored credential for {email}. Supply --oauth-token or --master-token.")
    if master_token and not args.store_master_token:
        from .storage.metadata import account_id_for_email
        account_id = account.id if account is not None else account_id_for_email(email)
        account_email = account.email if account is not None else email
        drive_auth: Any = _OneRunAuth(oauth, account_email, master_token, account.android_id if account else secrets.token_hex(8).upper())
    else:
        if account is None:
            raise AuthError("Could not determine account metadata for this download.")
        account_id, account_email = account.id, account.email
        drive_auth = auth
    def drive_factory(account_id: str) -> DriveClient:
        return DriveClient(drive_auth, account_id)
    manager = DownloadManager(drive_factory, listener=lambda event: print(event.get("job", {}).get("detailText", ""), file=sys.stderr), options=ManagerOptions())
    taskbar = create_cli_taskbar()
    download_started = False
    attention_requested = False
    try:
        initial = manager.add_job(args.url, account_id=account_id, account_email=account_email,
            destination=args.output_dir, file_dedup_mode=args.file_dedup,
            folder_dedup_mode=args.folder_dedup,
            drive_file_shortcut_mode=args.drive_file_shortcuts,
            drive_folder_shortcut_mode=args.drive_folder_shortcuts)
        download_started = True
        deadline = time.monotonic() + 86400
        final: dict[str, Any] | None = None
        while True:
            snapshot = manager.job_snapshot(initial["id"])
            if snapshot is None:
                raise RuntimeError("Download job disappeared.")
            taskbar.apply(resolve_cli_state(snapshot))
            if snapshot.get("isFinished"):
                final = snapshot
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("Download did not finish before the 24-hour limit.")
            time.sleep(0.05)
        if final.get("status") in ("completed", "failed"):
            taskbar.request_attention()
            attention_requested = True
        summary = json.dumps(final, indent=2)
        print(summary, file=sys.stderr if args.print_master_token else sys.stdout)
        return 0 if final.get("status") == "completed" else 1
    except Exception:
        if download_started and not attention_requested:
            taskbar.request_attention()
        raise
    finally:
        taskbar.close()
        manager.shutdown(wait=True)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    paths = AppPaths.resolve()
    try:
        backend, vault, oauth, auth = _runtime(paths, args.credential_backend)
        if args.command == "accounts":
            if args.accounts_action == "list":
                for account in auth.accounts():
                    marker = " (default)" if account.id == auth.default_account_id else ""
                    print(f"{account.email}{marker}")
                return 0
            if args.accounts_action == "set-default":
                account = _account_for_email(auth, args.email.strip())
                if account is None:
                    raise AuthError(f"No locally known account matches {args.email!r}. Run `rqrive-cli accounts list` to see available accounts.")
                if not auth.set_default(account.id):
                    raise AuthError(f"Could not set {account.email} as the default account.")
                print(f"Default account: {account.email}")
            return 0
        if args.command == "auth" and args.auth_action == "exchange":
            token = _read_secret(args, "oauth")
            if not token:
                raise AuthError("No OAuth token was supplied.")
            if args.store_master_token:
                if not backend.can_store():
                    raise AuthError("No writable credential backend. Select --credential-backend protected-file or use --print-master-token. OAuth token was not exchanged.")
                account = auth.exchange_oauth_token(token)
                print(account.email, file=sys.stderr)
            else:
                result = _exchange(oauth, token)
                print(result.master_token)
            return 0
        if args.command == "auth" and args.auth_action == "store-master":
            token = _read_secret(args, "master")
            if not token:
                raise AuthError("No master token was supplied.")
            if not backend.can_store():
                raise AuthError("No writable credential backend. Select --credential-backend protected-file or configure an OS keyring.")
            android_id = _validate_master(oauth, args.email, token)
            print(_store_master(auth, args.email, token, android_id))
            return 0
        if args.command == "download":
            return _download(args, paths, backend, vault, oauth, auth)
    except (AuthError, CredentialError, OSError, ValueError, RuntimeError) as exc:
        print(f"rqrive-cli: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
