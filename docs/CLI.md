# RQrive command line

`rqrive` opens the GUI when run without arguments and runs the CLI when any
arguments are supplied. `rqrive-cli` is the same CLI without the GUI runtime.

## Run or install from Git

The CLI only needs the base runtime dependencies, which do not include
PySide6. Run it directly from a Git URL with `uvx`:

```sh
uvx --from "git+https://github.com/y-samy/RQrive" rqrive-cli --help
uvx --from "git+https://github.com/y-samy/RQrive" rqrive-cli accounts list
```

Or install the `rqrive-cli` command with `pip`:

```sh
pip install "rqrive @ git+https://github.com/y-samy/RQrive"
rqrive-cli --help
```

Add the `desktop` extra only when you also want the GUI:
`pip install "rqrive[desktop] @ git+https://github.com/y-samy/RQrive"`.
Append a tag or commit to the URL, such as
`git+https://github.com/y-samy/RQrive@v1.2.0`, for a pinned install.
`pip` requires Python 3.14 or newer; `uvx` can download a compatible Python
interpreter automatically.

## Credential source and storage

Credential reads use this order: an explicitly supplied token, a CI-provided
`RQRIVE_MASTER_TOKEN`, Google Colab `userdata.get("RQRIVE_MASTER_TOKEN")`, the
OS keyring, then an existing credential file. Colab is an optional runtime
integration: outside Colab, its import is skipped and the other sources work
normally. CI and Colab values are read-only inputs. The CLI never writes back
to them.

Token storage is explicit. The keyring is preferred when available. If it is
unavailable, use `--credential-backend protected-file` to opt into a local
credential file. On Windows that file is DPAPI-encrypted. On Unix it is a
user-only permissions JSON file (`0600`). `--credential-backend none` disables
persistent storage. When no writable backend is selected, an OAuth exchange
with `--store-master-token` fails before contacting Google; use
`--print-master-token` or supply a master token for a one-run download.

Token options may be passed as switches for scripts, or through stdin to avoid
putting the value in process arguments:

```powershell
$env:RQRIVE_MASTER_TOKEN = Get-Content .\master-token.txt -Raw
rqrive-cli download --url "https://drive.google.com/file/d/FILE_ID/view" --output-dir .\out --email you@example.com
```

The global `--credential-backend` option goes before the command. `auto` is the
default and stores to the OS keyring only. `keyring` requires that backend;
`protected-file` explicitly permits file storage; `none` disables persistent
reads and writes. If both the keyring and protected file are available, reads
still prefer the keyring and writes prefer the keyring. A protected file is
used for writing only when `protected-file` was selected. The Windows file is
DPAPI-encrypted; on Unix it is JSON protected by owner-only file permissions.

## Commands

```text
rqrive-cli accounts list
rqrive-cli accounts set-default --email EMAIL
rqrive-cli auth exchange (--oauth-token TOKEN | --oauth-token-stdin) (--store-master-token | --print-master-token)
rqrive-cli auth store-master (--master-token TOKEN | --master-token-stdin) --email EMAIL
rqrive-cli download --url URL --output-dir DIR --email EMAIL [token and options]
```

List accounts:

```powershell
rqrive-cli accounts list
```

Set the default account by its listed email address:

```powershell
rqrive-cli accounts set-default --email you@example.com
```

Exchange an OAuth token and store the resulting master token. Storage mode
must be explicit if no keyring is available:

```powershell
rqrive-cli --credential-backend protected-file auth exchange --oauth-token-stdin --store-master-token
```

Exchange an OAuth token and print the master token to stdout:

```powershell
rqrive-cli auth exchange --oauth-token-stdin --print-master-token
```

Store a master token for an account:

```powershell
rqrive-cli --credential-backend protected-file auth store-master --email you@example.com --master-token-stdin
```

Download with a saved account credential:

```powershell
rqrive-cli download --url "https://drive.google.com/drive/folders/FOLDER_ID" --output-dir .\downloads --email you@example.com
```

Download using a supplied OAuth token for this run without saving it:

```powershell
rqrive-cli download --url URL --output-dir .\downloads --email you@example.com --oauth-token-stdin
```

Download using a supplied master token for this run:

```powershell
rqrive-cli download --url URL --output-dir .\downloads --email you@example.com --master-token-stdin
```

Use `--credential-backend none` to make a one-run download explicitly ignore
all persistent token sources. You must then provide a token for that run.

Store or print the master token while also running a download:

```powershell
rqrive-cli --credential-backend protected-file download --url URL --output-dir .\downloads --email you@example.com --oauth-token-stdin --store-master-token
rqrive-cli download --url URL --output-dir .\downloads --email you@example.com --oauth-token-stdin --print-master-token
```

Available download options:

- `--file-dedup copy|shortcut|hardlink`
- `--folder-dedup no_recursion|shortcut`
- `--drive-file-shortcuts follow|as_url|ignore`
- `--drive-folder-shortcuts follow|as_url|ignore`
- `--store-master-token` / `--print-master-token` when supplying a token
- `--credential-backend auto|keyring|protected-file|none`

Never pass tokens in command arguments for shared machines or visible process
lists; use stdin or a CI secret mapped to `RQRIVE_MASTER_TOKEN` instead.
