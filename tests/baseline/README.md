# Frozen baseline characterization

These development-only tests exercise the original monolithic application, not the migrated archive contract. They intentionally assert certain defects in the frozen implementation; passing them is not a security or release acceptance result. The fixtures are artificial, not exported Signal user data. The nominal fixture describes only a narrow synthetic parser profile (one-object JSONL envelopes for chat and chatItem, nested standardMessage.text.body, integer millisecond-like dateSent). It does not establish support for an actual Signal Desktop version.

## Run

Use CPython 3.11 or newer. From the repository root, create a separate frozen worktree using Git (no original exports involved):

```sh
git -c core.autocrlf=false worktree add --detach ../seb-baseline af88b54a015017b5618c59f9d6d60d0cd2e39145
SEB_BASELINE_ROOT="$(cd ../seb-baseline && pwd)" python -m unittest discover -s tests/baseline -v
```

PowerShell equivalent after creating the worktree:

```powershell
$env:SEB_BASELINE_ROOT = (Resolve-Path ../seb-baseline).Path
python -m unittest discover -s tests/baseline -v
```

The suite refuses to load an altered application blob. Temporary inputs and outputs are created and removed inside disposable test directories. Tests are standard-library-only; the original bundled interface resources should be present in the frozen worktree. The Windows symlink test may skip if the runner lacks symlink privileges; POSIX mode tests are not Windows ACL tests. Browser-oriented source checks are not browser execution, and duplicate output data is not a measured performance budget. Independently reviewed golden canonical fixtures, browser tests, scale measurements and real-world schema evidence are required separately.

The raw byte fixture inventory includes LF, CRLF, blank lines, malformed JSON, invalid UTF-8, BOM, duplicate keys, duplicate IDs, multi-key envelopes, unknown records and a missing final newline. Frozen byte lengths, physical line counts and digests are checked before application execution.

See [source-derived profile v1](schema-profile.md) for the pinned public upstream schema and the artificial desktop-v1 fixture. The source-derived fixture is not a captured production export.

## Nominal migration comparison

After a candidate entrypoint exists, compare it with the frozen source:

```sh
python tests/baseline/compare_nominal.py \
  --baseline-script ../seb-baseline/signal-export-beautifier.py \
  --candidate-script ./signal-export-beautifier.py
```

The comparator runs both CLIs on independent identical synthetic sources, checks source immutability, and compares every generated directory and file. Only the legacy marker timestamp and the two known build-date fields in data.js are normalized. Unexpected paths, changed payloads and asset differences remain visible. It returns nonzero on differences. This is a nominal migration equivalence check, not a release acceptance test. The CI suite verifies the comparator against the frozen baseline and deliberate synthetic differences.
