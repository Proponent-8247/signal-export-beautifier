# Private canonical record contract v1.0.0

This is the encoding for the initial source-derived Desktop v1 adapter. It is a private representation, not a share/export schema. Consumers must check the major version. A supported envelope does not imply all its variants are interpreted.

## Acquisition and identity

The caller provides seekable binary streams for metadata.json and main.jsonl, from verified read-only acquisition or a staged private byte copy. The adapter neither opens source paths nor writes files. The caller must consume the complete stream and verify acquisition before publication. A second full digest check detects changed stream content; failed or interrupted iteration cannot yield a complete result.

Inventory entries include relative logical name, exact byte length and full lowercase SHA-256. The logical record namespace is SHA-256 of UTF-8 ASCII lines in fixed order: metadata.json, then main.jsonl; each line is name, TAB, decimal byte length, TAB, lowercase digest, LF. It does not imply cross-snapshot identity. A later complete source snapshot additionally inventories media. Metadata is one raw record; main.jsonl is split at LF (CRLF retained, no artificial empty final record). Record offsets are zero-based bytes, ordinals one-based per file, length includes line termination, digest hashes the exact raw span. Blank lines are retained.

Canonical ID grammar: namespace + colon + kind + colon + identifier. Frame record identifiers are file name + colon + ordinal (record kind "record"); stable entity IDs for chat/recipient use exported decimal uint64 values; message IDs use main.jsonl ordinal because the schema has no native message ID. Nested entities extend owning message ID with colon-delimited relationship and zero-based source-array index. A record ID is always unique even when native IDs conflict. Duplicate native IDs are retained and diagnosed; no overwrite. Quote candidates use exact conversation, author and sent timestamp; never fall back to approximate matches. Multiple matches are ambiguous.

## Record fields

Each record is a JSON object with schema ("v1.0.0"), namespace, id, kind, raw (file, file_sha256, offset, length, ordinal, sha256), disposition, diagnostics (stable reason codes, no raw content), source (parsed private object or null), and payload (interpreted fields or null). Dispositions: interpreted, retained-unknown, malformed, duplicate, unsupported, blank. Strict completeness requires every nonblank record interpreted, valid supported metadata/header, no conflicts or unresolved required references. Blank is inventoried and not itself an error. Unsupported versions never produce interpreted frame payloads. Unknown fields are retained; unsupported semantics must be flagged, never represented as complete.

JSON decoding uses UTF-8 strict, rejects BOM, duplicate keys at all levels, nonfinite numbers and unpaired surrogate code points. Decimal JSON numeric tokens are parsed exactly, not through binary float; serialization preserves numeric value with deterministic JSON encoding. Original token spellings remain in raw bytes. No canonical record replaces the source bytes.

## Source profile

Explicit registry entry desktop-plaintext-v1, adapter v1.0.0. Metadata version must be JSON integer 1 and the first physical JSONL record must be flat BackupInfo with version decimal string "1". Later records must have exactly one frame key. The pinned source profile identifies official schema and limitations; real-world conformance requires additional evidence. Unknown versions are preserved with no interpretation. No fallback to heuristic legacy parsing. Source reports expose only bounded decimal version numbers and fixed type/absence categories; arbitrary version strings and other metadata are never copied to diagnostic reports. These diagnostics do not change the canonical record representation.

Typed timestamp is {field, original, unit, precision, utc_ms, status}; millisecond fields use canonical decimal strings (uint64), including epoch "0"; missing and invalid remain distinct and have null utc_ms. Date display is a separate layer. Text is exact, body ranges retain source UTF-16 code units. Message direction is explicit oneof (incoming, outgoing, directionless); missing/invalid is not inferred. Preserve original message variants, all revisions in source order, reactions, quotes and attachment metadata without fixed caps. Polls and events must never be fabricated as standard messages. Initial interpretation support is intentionally narrow; raw preservation of other variants does not establish interpretation.

Media references carry owner ID, logical attachment ID, declared metadata, locator integrity fields and unresolved availability; no filename matching or file reads by the adapter. Resolution and policy projection are separate interfaces.

## Compatibility

Unknown canonical major versions must stop interpretation. Version increments are explicit and migrations preserve the raw ledger and original source bytes. The private source field is never directly passed into a sharing derivative.
