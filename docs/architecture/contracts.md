# Versioned component and data contracts

v1.0.0 | Normative target; exact field encodings to be frozen with contract fixtures before implementation

This document defines required semantics. Type names are illustrative, not implementation claims.

## A. Source adapter

An adapter declares its identifier, version, supported input envelope/schema and detection rules. Detection is read-only and returns confidence, explicit compatibility status and diagnostics. Ambiguous or unsupported schema is not silently accepted. Versionless inputs may be supported only through a tested explicit profile, not broad recursive guessing.

- SourceSnapshot: source namespace/ID, file inventory with relative names and full SHA-256/byte sizes, stable snapshot digest and input metadata. Exclude local absolute paths from portable identity.
- RawRecordRef: source file digest, byte offset and length, line number/ordinal, exact record digest; source bytes recoverable from the private package or verified external reference. Non-JSON, blank, malformed and duplicate records remain inventoried.
- AdapterResult: stream of canonical records plus raw references, typed diagnostics and per-record dispositions. Adapter must not write source, render HTML, use global settings inferred from arbitrary record content or access network.
- Source field extraction uses schema-defined precedence and types; duplicate JSON keys are explicitly reported rather than silently last-wins.

## B. Canonical domain

The canonical format is versioned JSON/JSONL and self-describing. Preserve original input bytes in the private layer; the canonical layer is a structured representation, not a replacement for raw bytes. A canonical record carries schema version, stable record ID, source namespace, raw references, record kind, typed payload, preserved extension/unknown fields, diagnostics and identity/interpretation status.

Required logical entities:

| Entity | Required semantics |
|---|---|
| Conversation | Source-scoped ID, exact title/aliases as available, type and participant references |
| Recipient | Source-scoped ID, stable service identifiers where exported, aliases, provenance; no identity inferred from name alone |
| Message | Stable source ID or documented deterministic fallback, conversation, author ref/status, direction/status, exact body, ranges/mentions, typed timestamps, attachment/reaction/quote/revision refs |
| Revision | Original message ref, exact revision identity, body/ranges, attachments, raw ref, timestamp and ordering evidence |
| Quote | Target identity or exact available reference, quoted text and resolution state; no timestamp-only guesses when ambiguous |
| Reaction | Emoji, author/time if exported, source ref, missing-field status |
| Attachment | Source logical ID, declared MIME/name/size/hash, observed size/hash/type, resolution and availability state, content reference |
| Event/call | Typed source event/state and actor/time references; no invented values |
| Unknown record | Raw reference, unknown kind/schema and diagnostic; canonical wrapper when safe |

Timestamp: retain original typed field/value, known unit and precision, normalized exact integer or decimal-string UTC instant when valid, and status (known/missing/invalid/ambiguous). Precision is not inferred solely from numeric magnitude when schema provides units. Distinguish sent/received/server/edit timestamps. Avoid Python float and JS Number for high precision; pass exact values as strings where required. Render timezone and date separately.

Fallback ID must include source namespace and durable record identity (e.g. source file digest and ordinal or exact record hash with duplicate ordinal). Native IDs are preferred; collisions are diagnostics, not overwrites. Snapshot-scoped fallback identity is not proof of cross-snapshot sameness. Deterministic order uses exact available timestamp, source order and stable identity; missing timestamps retain an explicit unknown status. Cross-device matching is a future contract, not an automatic merge.

Maintain a disposition ledger per raw record: interpreted, retained-unknown, malformed, duplicate/conflicting, unsupported, or excluded by explicit projection policy; these are distinguishable states rather than one generic error. Track one-to-many and many-to-one mappings without discarding underlying records. Inventory counts must reconcile with the source, including blank lines.

## C. Media resolver and content store

Resolver input: typed attachment reference, source snapshot, allowlisted media root(s), and verified index. Resolver output: resolved verified content reference, absent, unresolved, ambiguous, mismatch, rejected-unsafe or error plus reason/provenance. Only explicit path/identifier defined by the schema and/or verified full digest may establish attribution. A digest mismatch, path violation or ambiguity is terminal for that candidate; never fall back to approximate size/name.

Filesystem access is restricted to allowed regular files. Validate at actual open/read time, not just lexical string comparison. Reject symlink/reparse point traversal and path changes; use platform-appropriate handle-based validation, fail closed when unavailable. Hash from opened file, stream bytes to staging, compare expected metadata and copied digest; detect changes before publication. MIME sniffing is bounded and type policy conservative. Blob storage keys use full SHA-256, with original filenames retained as metadata, not trusted paths.

## D. Privacy and view projection

Private canonical/archive data can contain sensitive material. It is not passed wholesale to a renderer. Projection request includes mode (private viewer / share), explicit conversation IDs, policy version, allowed metadata scope, media behavior, redaction/identity rules and completeness policy. Policy output is a sanitized, versioned view plus scope summary and redaction diagnostics. A single-chat export cannot inherit global settings or other chats merely because they appeared in the root.

Policy checks serialized data, templates, media and generated assets, not just visible DOM. Consider filenames, previews, metadata embedded in media, scripts, notes, group membership, logs and copied originals. Default derivative excludes raw exports and secret fields; metadata that is necessary for interpreting selected records is explicitly allowlisted. Some media may itself contain identities: warn, omit, or apply separately reviewed sanitization; no claim of anonymous output.

## E. Archive, build lifecycle and index

Public application operations: inspect(source, options), plan(source, destination, selection, policy), build(plan), verify(archive, expected manifest), export(archive, projection), recover(destination). Proposed CLI retains legacy flags and adds explicit verbs without silently changing their meanings. Noninteractive invocation must never prompt. Status/diagnostics returned structurally, with progress events decoupled from business logic.

Archive generation state: planned -> staged -> verified -> committing -> committed, or failed/cancelled/recoverable. A completed marker is written only after validated publication; it is not authorization to delete arbitrary data. Use exclusive locking, same-filesystem staging and an independently verified prior generation. Prefer immutable generation directories and an atomic pointer/rename scheme supported by the target filesystem, with documented crash recovery for platforms where replacing nonempty directories is not atomic. Recovery after every interrupted transition must preserve at least the prior valid generation. Never write source.

A derived search/index cache may use standard-library SQLite, with schema version, transaction boundaries, bounded memory and explicit rebuilding. Cache key includes verified source content identity plus canonical schema, adapter version, application semantic version, policy ID/config digest and exporter version. Cache is disposable and never the authority. Invalidate affected outputs on source, schema, policy or version change; removed inputs must not survive an updated derivative. D3 requires tested invalidation and deterministic full rebuild equivalence for any reuse implemented; a full incremental import command is deferred.

## F. Exporter interface

An exporter declares format ID/version, capabilities, supported view schema and asset requirements. Input: scoped validated projection and verified content references, destination staging capability; output: artifact inventory, diagnostic/completeness report and media dependency closure. No direct raw-source access, network, unscoped global data or arbitrary filesystem writes. HTML and JSON/JSONL exporters ship in D3; later exporters register explicitly. A machine-readable derivative is scoped and distinct from raw/private canonical data.

HTML source resources are modular; the packaged browser code must work via file:// without an external server. Use safe offline script loading, restrictive CSP compatible with the packaging strategy, context-safe DOM operations, stable IDs, bounded DOM/windowing, searchable chunk/index data and asset URLs generated by the trusted storage layer. A self-contained chat bundle includes its own required assets and only its scoped data; it is not assumed to be a single HTML file.

## G. Manifest and verifier

Manifest v1.x includes format/schema IDs, application version and immutable commit identifier where available, adapter/version, source snapshot/inventory digest, input files and raw-record inventory, canonical files, output files (portable relative path, size, full SHA-256, role), mapping/disposition summaries, completeness status, selection/policy digest, options that affect content, build time, warnings and provenance references. Keep secret-bearing private source details out of shared manifests. Derivative manifest may reference an opaque private provenance identifier if source hash disclosure is not approved.

Canonical digest algorithm and manifest self-reference exclusion must be documented. Use deterministic serialization and ordering; exclude only explicitly listed volatile fields from semantic equivalence comparisons. Verify manifest grammar, duplicate paths, safe containment, inventory closure, exact size/hash, mapping/count invariants, content references, scope and completeness. Strict verification rejects unexpected files except explicitly documented operational exclusions outside the payload. Distinguish valid complete, valid incomplete, invalid and unsupported. Do not conflate a locally generated manifest with an authenticated external signature.

Verifier implementation is independently callable and must not regenerate expected hashes from the same candidate files as its only validation. Tests include externally frozen fixture manifests, tampering and independent reconciliation.
