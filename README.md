# Signal Export Beautifier

A local, Signal-inspired viewer for existing Signal Desktop exports. It does not access live Signal databases, export messages from devices, or establish message authenticity.

**Development preview:** This checkout is not a verified preservation or sharing tool. Use synthetic test exports only. The legacy renderer can omit or misinterpret data, include unrelated sensitive details, and replace a previously marked output directory. Never use your original export as an output directory. Keep outputs private until the preservation, security and sharing implementations have been independently validated.

## Requirements and installation

CPython 3.11–3.14 on Linux or Windows. No mandatory third-party runtime packages or Node.js. Use a virtual environment, activate it using your platform's normal procedure, then install from this checkout:

```sh
python -m venv .venv
# Activate the environment before running the following commands.
python -m pip install --require-hashes --only-binary=:all: -r requirements-build.lock
python -m pip install --no-build-isolation --no-deps .
```

The optional interactive interface requires the separately declared and locked dependencies:

```sh
python -m pip install --require-hashes --only-binary=:all: -r requirements-interactive.lock
```

Installation may require network access to acquire dependencies; viewing and noninteractive rendering use local resources. A source checkout also supports the original entrypoint `python signal-export-beautifier.py`. Images, HTML templates, CSS and ordered JavaScript fragments are packaged automatically; do not copy images alongside the script.

## Usage

Run against a synthetic fixture directory containing `metadata.json`, `main.jsonl` and optionally `files/`. Select a new, disjoint output path:

```sh
python -m signal_export_beautifier -i /path/to/test-export -o /path/to/new-preview --all-chats --no-interactive --no-media --hide-owner
```

The installed command `signal-export-beautifier` accepts the same flags. With the optional dependencies installed, invoking without flags starts the interactive interface.

| Flag | Behavior |
|---|---|
| `-h`, `--help` | Show command help |
| `-i`, `--input` | Export directory |
| `-o`, `--output` | Output directory |
| `--all-chats` | Select all conversations |
| `--no-interactive` | Noninteractive mode when input and output are supplied |
| `--no-media` | Omit attachment copies in the legacy viewer |
| `--hide-owner` | Suppress selected account details; not anonymization |
| `--debug` | Legacy diagnostic reports; may contain sensitive data |

Open the generated `export.html` locally. Per-chat pages are found under `chats/`. The legacy output includes data scripts and assets; individual pages are not guaranteed to be independently portable or safe to share. Do not treat output as proof of completeness.

## Architecture

The source package separates CLI and optional terminal interaction, importers, configuration and models, recipient and message logic, media handling, privacy, application orchestration, archive output and resource loading. The viewer's numbered JavaScript fragments are concatenated in a fixed order into a single classic script, retaining compatibility with local-file viewing. Domain changes are separate from mechanical extraction.

See the architecture specifications in the source repository for the intended preservation and verification contracts. They describe requirements, not currently verified capabilities.

## Privacy and license

Treat source exports, diagnostic reports and generated files as sensitive. Store them securely with appropriate access controls and encryption at rest. The project license is in LICENSE. The Signal-inspired assets and marks are inherited from the original repository; no affiliation with Signal is implied.
