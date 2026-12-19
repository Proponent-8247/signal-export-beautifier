# Acceptance and verification specification

v1.0.0 | Target release gates; no tests claimed executed

## Gate sequence

| Gate | Required outcome |
|---|---|
| G00 Baseline | Pinned source; exact finding register; synthetic fixtures with known raw bytes, expected counts, hashes and edge cases; supported schema profiles and platform matrix documented. Characterization records known defects, not acceptance of them. |
| G01 Structural extraction | Legacy entrypoint/flags tested, Python and frontend resources extracted, wheel contains all assets, dependency direction checked, mechanical changes distinguished from semantic fixes. Normal supported fixture behavior is equivalent except explicitly tracked defects. |
| G02 Domain fidelity | Exact source record inventory reconciles; malformed/unknown/duplicate inputs accounted for; exact text, timestamp precision, identity and history retained; ambiguity not fabricated; golden canonical outputs independently checked. |
| G03 Filesystem/media security | Traversal, absolute/UNC/device paths, symlink/reparse points, races, overlap, filename collision, malicious type, expected-hash mismatch, ambiguity and changed input rejected or represented unresolved with explicit status. No external reads/copies or original writes. |
| G04 Privacy | Private vs derivative separation; canary identifiers and keys from unrelated chats absent from every shareable artifact, including hidden JS data, settings, manifests, logs and media filenames. Owner-hide semantics documented. Debug and optional sensitive data confined to private destinations. |
| G05 Transaction and integrity | Manifest verified independently; tamper/missing/extra-file rejection; interrupted writes, cancellation, disk full, permissions, concurrent rebuilds, stale locks, rename/commit failures and recovery exercised. Prior verified generation survives all precommit failures. |
| G06 Viewer and portability | Chromium/Firefox, Windows/Linux applicable matrix; offline and file:// launch; moved single-chat bundle works alone; CSP/escaping/active media behavior tested; full search, stable jumps, multi-year and DST display, pagination, accessibility and existing UI workflows. |
| G07 Performance | Deterministic builds and content reuse equivalence; large synthetic corpus measured with bounded memory and DOM, full search and old-message navigation. No undocumented data loss under resource pressure. |
| G08 Supply chain | Runtime/build dependency inventory, SBOM, license/asset attribution, vulnerability review, pinned CI actions, isolated tests with least privilege, reproducible packaged asset inventory, installation smoke tests. |
| G09 Independent verification | Fresh reviewer and clean execution at exact candidate SHA, all finding reproducers pass, requirements mapped to test/evidence, full suite and fault tests pass, deviations explicitly approved, no unresolved release-blocking findings. Integration only after documented approval. |

## Test matrix

Supported baseline target: CPython 3.11 through current supported project-declared Python versions; CI at minimum oldest and newest supported version on Windows and Linux, plus all intermediate versions for unit/contract tests. Test Chromium and Firefox on supported platforms with both local-file and localhost contexts where applicable. Test installed wheel and source checkout; terminal noninteractive operation with no optional UI dependency. Separately initialize the optional hash-locked Textual environment and test guided planning, explicit scope selection, mutation gating, progress, verification and recovery inspection on Windows and Linux. Verify one-command first initialization and subsequent offline environment reuse; stale, unrecognized, and CLI-only environments must not be silently replaced. Exercise a separate attachment gallery across exported conversations and nested revisions, type/status filters, source-message jumps, adjustable attachment pages (25/50/100/250/500, default 100; maximum 500 rendered cards), stable position and filters during resizing, safe preview/download and excluded/unavailable references. Platform-specific limitations require explicit support boundaries and failing/warning behavior. Real Signal exports are not necessary to run the synthetic suite; real-world schema compatibility claims require representative, explicitly authorized and sanitized fixtures or local validation with non-sensitive results only.

Minimum cases:
- JSONL byte inventory: CRLF/LF, BOM policy, invalid UTF-8, malformed/truncated lines, blank lines, duplicate keys and IDs, schema/version changes, unknown fields/envelopes, deep/large inputs and missing metadata.
- Exact message bodies: whitespace, NUL/line endings, Unicode/emoji/RTL, code and paths, long hash-like strings, multiline text, formatting offsets and mentions.
- Chronology: same-second distinct millisecond records, exact time units, DST fold/gap, UTC vs local display, year rollover and missing/invalid values.
- Relations: duplicate/ambiguous identities, replies, revisions with historical attachments, several intermediate edits, reaction author/time, unsupported events and group/call metadata.
- Media: known digest, mismatch, missing, ambiguous same name/size, conflicting declared/observed metadata, content change during read, malicious paths, Windows names, symlinks, active HTML/SVG and safe downloads.
- Privacy: canary secrets and unrelated conversation identifiers planted throughout records, metadata, debug, names, links, serialized data and assets; strict scope verification; owner hidden is not anonymity.
- Reliability: cancellation at each state, permission denial, low disk, failed copy/write/rename, concurrent builds, stale/incomplete generations, unsafe overlap, source mutation, manifest tampering.
- UX: full search across pages, stable message IDs, visible incompleteness, full dates, correct grouping, no third-party requests, copy and navigation, portable single-chat export, accessible keyboard operations.

## Provisional performance acceptance budget

Use deterministic generated workloads and record runner OS, CPU, RAM, filesystem, dataset size, cold/warm cache, elapsed time, peak RSS, output bytes and browser metrics. Baseline targets on a documented 4-vCPU/8-GiB machine with SSD:
- 100,000 messages plus 1 GiB media: successful complete build with <= 1 GiB peak Python RSS.
- 1,000,000 messages plus 10 GiB media: successful complete build with <= 2 GiB peak Python RSS; streaming media I/O, no full dataset retained simultaneously in Python; scale suite may run separately.
- Viewer DOM window <= 500 rendered message rows during ordinary navigation, excluding deliberate print/export mode; searchable history is not limited to this window.
- On 100k-message fixture after index initialization, target p95 search response <= 1 second and page navigation <= 500 ms measured on declared browser/runner.
- No unexpected duplicate blob copies within one package; quantify intentional portable derivative duplication. Record build throughput and disk overhead; set elapsed-time release target after reproducible baseline measurement.

These are proposed measurable targets, not observed performance. Changes require documented evidence and review before release, never after failing solely to make tests green.

## Release evidence and handling

Each requirement and finding has a stable mapping to one or more test cases and independent evidence. Record exact candidate SHA, environment, test commands, fixture and artifact hashes, pass/fail/skip counts, logs without personal data, and any residual issues. Skipped tests are not passes. Security findings require negative regression tests and independent reproduction or a documented rationale if reproduction is infeasible. A strict-mode success implies reconciled supported coverage, verified files and declared scope; a best-effort output must remain visibly and machine-readably incomplete.

No real private chat exports, private keys, personal identifiers, recovery logs or development coordination artifacts are included in distributable packages. Build from an explicit allowlisted package layout. Release publication is a distinct reviewed operation.

The dense 100k gallery acceptance fixture additionally verifies exact reference counts, 100-card/500-card boundaries, last-page navigation, attachment-kind filtering, nested revision references, and records gallery p95 and sampled browser-process-tree RSS. Gallery-specific timing and RSS are measured observations until a separately reviewed budget is established.

Viewer restoration acceptance covers searchable bounded conversation navigation, active chat header, calls/files tabs, explicit/system appearance and desktop independent scrolling, plus default-on viewport media lifecycle (maximum 12 passive elements, one manual preview), offscreen release, manual-mode fallback, no active types/remote requests and unchanged scoped counts. Output selection accepts existing ordinary/empty folders as parents and existing viewers as sibling-version targets; exact publication remains atomic no-replace. Test existing contents, permissions and prior manifest integrity, ancestor rejection, and actual path reporting.
