# Signal Export Beautifier

A local, offline viewer and preservation tool for existing Signal Desktop exports. It does not access live Signal databases, retrieve messages from devices, or establish message authenticity.

**Development preview.** Independent acceptance, real-export compatibility, browser, scale and fault-injection verification are still required before production use. Test with synthetic exports only. Do not use your original export as an output directory.

## Installation

CPython 3.11 or newer on Linux or Windows. The CI qualification matrix covers 3.11–3.15; newer versions may be tried but are not certified until tested. The optional builder still requires compatible locked dependencies. No third-party packages for the archival engine or noninteractive CLI, and no Node.js. The optional Textual builder replaces the legacy interactive prompts; the unsafe legacy renderer is not included. Start the builder directly from the checkout. On first launch, a local isolated environment is initialized; subsequent launches use it without network access or package installation.

**Windows:** double-click `start.cmd`, or run `.\start.cmd` in PowerShell or Command Prompt.

**Linux:**

```sh
./start.sh
```

Use `sh start.sh` if executable permissions were not retained when extracting a source distribution. Python must already be installed (including the venv module on Linux). An environment that is stale, incomplete, or not initialized by this script is refused without changing it; launch with `--env-dir .venv-new` to create a fresh one. `--check` checks the launcher without entering the interactive screen.

For an initialization-only workflow (includes the optional terminal builder by default):

```sh
python init_env.py
```

On Linux, launch `.venv/bin/python -m signal_export_beautifier.tui`. On Windows, launch `.\.venv\Scripts\python.exe -m signal_export_beautifier.tui`. After activating the environment, the `signal-export-beautifier-tui` command is also available. Use `python init_env.py --cli-only` for a dependency-free runtime or `--env-dir NEW_DIRECTORY` for another fresh environment. Existing environments are never overwritten. The initializer installs the hash-locked build and optional UI wheels, installs the local package without dependency resolution, and runs pip check.

Dependency installation may require network access; archive operations and viewing use local files. The source checkout also supports `python signal-export-beautifier.py`. Run `python -m signal_export_beautifier --help` and subcommand help for supported arguments.

## Guided terminal builder

Use **Browse** next to each path to navigate local folders with the keyboard or mouse. Open a listed folder with Enter or a click, use Up/Home/Drives (Root on Linux), then Use folder. The original-export picker can also select `metadata.json` or `main.jsonl` to choose its containing folder. For a new private archive or derivative, browse to an existing parent and enter a single unused folder name, then Use new name. Selection does not create files or folders; Plan, Build and Export still perform their existing validation. Escape cancels without changing the field. Manual path entry remains available (current-user home shorthand is supported, named-user home shorthand is not); operating-system clipboard shortcuts depend on the terminal. Brief inline notes explain each stage and option; hover over any control for its individual purpose. Unsupported links, unsafe or ambiguous names, and inaccessible folders are not browsable. Ordinary directory browsing omits unsafe siblings; archive inventory validation remains strict. The picker can be cancelled during a directory scan (the underlying read-only filesystem request may take longer to return).

Enter explicit, disjoint original export, private archive and new derivative paths under directories you control. Plan first (read-only), then select Build private archive to publish the reviewed inventory. Load conversations from a verified private generation and explicitly select the conversations to export. Include media, show owner and best-effort interpretation are opt-in; the default is strict, owner hidden and no media. Select HTML, JSONL or both, and choose scoped share (default) or private viewer for sensitive conversation profiles, membership and audit metadata. Export checks the loaded generation digest and requires the original source path or an explicit detached-source acknowledgement. The interface stays responsive during operations, shows non-sensitive phase progress and refuses ordinary quit while an operation is active. Verification and recovery inspection are available; explicit promotion/quarantine and advanced redaction remain CLI operations. Display labels are local private information, not diagnostic logs. If opening an existing archive with an unavailable or unknown original path, explicitly select detached mode. Known source paths cannot be bypassed by that option.

## Workflow

Use separate, disjoint directories for input, private preservation, and each derivative. Replace the example paths and IDs with your own.

```sh
python -m signal_export_beautifier inspect -i /path/to/test-export
python -m signal_export_beautifier plan -i /path/to/test-export -o /path/to/private-archive
python -m signal_export_beautifier build -i /path/to/test-export -o /path/to/private-archive
python -m signal_export_beautifier list -i /path/to/private-archive
python -m signal_export_beautifier export -i /path/to/private-archive -o /path/to/new-view --original-source /path/to/test-export --chat CONVERSATION_ID --format both
python -m signal_export_beautifier verify -i /path/to/new-view
python -m signal_export_beautifier recover -i /path/to/private-archive
```

The installed `signal-export-beautifier` command accepts the same subcommands. `--all-chats` explicitly selects all listed conversations; repeat `--chat` for a subset, or use `--chat-stdin` with a redirected JSON array of stable IDs for large selections. `list --labels` includes private display labels for local selection only. Export requires `--original-source SOURCE` or `--detached-source` (only when the original location is unavailable or unknown). Both modes reject destinations beneath recognizable export roots before staging and publication; detached mode cannot prove the historical source location. Use `--expect-source-sha256` on build to pin the plan's source digest and `--expect-manifest-sha256` where supported to pin a previously recorded manifest hash.

The private archive contains immutable generations and exact source-byte objects, including raw data outside the selected conversation. A verified generation is published by replacing the CURRENT pointer only after its contents are checked. Earlier generations are retained. Recovery lists candidates; promotion is explicit and requires a pinned candidate manifest hash. To isolate an invalid non-current staging generation, use `recover -i ARCHIVE --quarantine-generation ID --expect-current-manifest-sha256 DIGEST` after checking the recovery listing and verifying CURRENT. This moves the candidate to an archive-owned quarantine name; it never deletes bytes or reclaims disk space. Valid, incomplete, unsupported and current generations are not eligible. Do not manually edit archive files.

Derivatives are published to a new directory; an existing destination is refused. Explicit `--mode private-viewer` includes scoped contact details, selected group membership and settings, and source record ordinal/byte-span diagnostics in HTML/JSONL. It excludes keys, raw records, source paths, source digests and unrelated participants. This mode can expose names, phone numbers and notes; do not share it without review. Open `export.html` locally for HTML exports. JSONL exports contain scoped machine-readable messages. The default omits media and hides the owner's display identity. `--include-media` explicitly opts in to verified attachment downloads and supported inline previews. `--redact-file` takes a UTF-8 file with one case-sensitive literal per line; it cannot be combined with media. Hiding the owner or literal redaction does not guarantee anonymity.

Strict mode refuses incomplete interpretation. Explicit `--best-effort` permits a marked incomplete generation or derivative after review and returns exit status 3. Unknown source variants are retained in the private raw objects, not silently converted to supported messages.

The offline viewer offers conversation, sender, local date range and content-type filters, plus exact text search across all pages. Inline message text is displayed in full, with bold, italic, strikethrough and monospace formatting from supported UTF-16 source ranges. The global Conceal spoilers setting controls spoiler presentation for the open viewer session only; it is not redaction. Message information shows scoped IDs and available timestamps (including exact UTC milliseconds), while large attachment, reaction, poll, event and delivery collections are paged without dropping records. Invalid and ambiguous timestamps are distinguished from missing timestamps. Search includes supported displayed text, revision and quote text, reactions, poll options/voters and event labels; it is not a search of the complete private metadata or attachment contents. A single matching parent message may contain multiple matching revisions. Jump to newest locates the latest dated matching message (or the last result when none has a known date). Returning from another viewer tab retains the message page and scroll position for the unchanged conversation. Revision histories are paged, including nested revisions; only one history is open at a time. Quote and event jumps reveal the exact included revision on its history page. Time-zone display includes the year, milliseconds, and zone offset or abbreviation; input timestamps remain unchanged. Calls and media filters show corresponding history records. Standalone call-link histories are explicitly selectable using stable call-link IDs; they are not fabricated chat threads and do not invent a sender or direction. The separate Media & attachments tab lists every eligible message attachment reference (including long-text sources; quote thumbnails and link-preview images remain private) in the selected conversation or across all exported conversations, including eligible nested revisions. It has its own type filter, exact count, adjustable pages of 25, 50, 100 (default), 250 or 500 references, and jumps to the originating message or revision. Changing cards per page keeps the current conversation and type filters and the page containing the previously first reference, without re-indexing. The setting lasts for the open viewer session; message and revision pages remain at 100. It does not inherit message search filters or expose unselected source data. Repeated attachment references are shown in context; storage remains deduplicated. Excluded/unavailable references have no download or preview. Opted-in media keeps its original digest-addressed `.bin` download; supported raster images, audio and video have a user-activated inline preview with native browser decoding and controls. Only one preview is active at a time, with no autoplay. Preview eligibility uses observed byte signatures, not supplied filenames or MIME claims. Unsupported types, including HTML, SVG, PDF and unknown files, remain download-only. If a supported container cannot be decoded, the download remains available. Hash and signature checks do not establish malware-free content; keep the browser patched.

Preview archive and derivative formats are version-bound; keep the original export and rebuild into a new disjoint destination when the application version changes. An earlier preview is not silently migrated. The build flag `--reuse-verified` may reuse an existing verified matching generation; changed inputs or incompatible versions cannot use that shortcut.

The old one-step rendering flags are intentionally rejected before any writes. Use the build/list/export sequence instead. There is no automatic conversion of legacy output directories. The old renderer and its inherited artwork are preserved in repository history, not distributed as an alternate insecure execution path.

## Privacy, verification and limitations

Never share the private archive. It can include keys, profiles, unrelated conversations, and other sensitive source bytes. Private workspaces use restrictive permissions and handle-relative access checks; these are not encryption. Protect the source and archive with appropriate encryption and access controls. List and export verify the pinned manifest, original record streams and canonical/media ledgers; export additionally verifies each emitted media blob. They deliberately do not reread unrelated raw objects. Use the private archive verify command for whole-archive integrity. A complete scoped derivative does not certify all private objects. Derivatives are scoped, not necessarily anonymous: content itself may identify participants. Verify a derivative against a trusted manifest hash before relying on its integrity. A hash proves byte consistency, not authenticity of the original messages.

Supported source formats are explicitly interpreted; the current adapter covers a source-derived Signal Desktop v1 export schema. CI additionally checks the pinned libsignal synthetic exporter golden fixture. A live Desktop export and additional record variants require further evidence. Unsupported or ambiguous data fail closed in strict mode. Local viewing does not require an online service. Browser support, performance, security and compatibility must be established by the acceptance gates.

## Architecture and license

The source package separates source acquisition, canonical records and relationships, verified media, private storage and generation publication, projection, derivative verification, offline viewer and CLI. The architecture specifications describe the intended contracts and acceptance requirements. The project license is in LICENSE. No affiliation with Signal is implied.

### Destination parent permissions

Create archives and derivatives under a directory you control. On Linux the immediate parent must be owned by the current user and not group/world writable. On Windows the immediate parent must have a verifiable DACL with directory-mutation rights limited to the current user, SYSTEM and built-in Administrators. Shared or broadly writable temporary directories are refused; use a dedicated protected directory instead. Existing source permissions are not modified.

`build` and `export` accept `--progress` for phase-only progress on stderr; stdout remains machine-readable JSON. The phase output does not include source paths, identities, message content, or private cache keys.

Long messages are rendered in full when the source contains the full inline body or a verified UTF-8 `longText` object. Full text is message content, including in no-media exports, and is subject to text redaction. The original inline body and object remain in the private archive. Missing, invalid or over-16-MiB long-text objects cannot be silently treated as complete; strict projection refuses them, best-effort shows the available inline text with a warning. No network retrieval is attempted. The pinned Signal Desktop exporter can truncate at source, so absent source content cannot be reconstructed.

The viewer orders root messages by their exact known UTC timestamps (ties retain source order; unknown timestamps appear last). Machine-readable JSONL retains source order and revision structure. Combined search filters must match the same root or revision record. Matching revisions have direct navigation; the gallery uses verified per-record attachment counts and loads only the chunks needed for the requested page.

In the Media & attachments view, select Images to browse all selected images sequentially, across gallery pages. Preview controls provide previous/next, actual-size/fit and keyboard arrows in the control panel. Only user-requested media is decoded; original downloads remain available. Launchers accept CPython 3.11 or newer and fall back to supported installations (including versioned Python 3.15), or accept an explicit `SEB_PYTHON` executable path. Environment readiness checks now import and construct the terminal app without launching it.
