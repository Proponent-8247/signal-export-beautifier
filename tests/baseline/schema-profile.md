# Source-derived plaintext export profile v1

This profile records the source evidence used to construct the synthetic `desktop-v1` fixture. It is a schema reference for future adapter work, not an assertion that the legacy tool fully supports this release or that the synthetic file was produced by Signal.

## Pinned upstream evidence

- [Signal Desktop v8.39.0, commit 87c24f99d3e204355dea855b1cf7f61f9c6749ab](https://github.com/signalapp/Signal-Desktop/tree/87c24f99d3e204355dea855b1cf7f61f9c6749ab). The package metadata identifies version 8.39.0 and libsignal-client 0.109.3.
- [Export acquisition](https://github.com/signalapp/Signal-Desktop/blob/87c24f99d3e204355dea855b1cf7f61f9c6749ab/ts/services/backups/index.preload.ts#L457-L497): plaintext JSONL file, local metadata version, optional media.
- [Version constants](https://github.com/signalapp/Signal-Desktop/blob/87c24f99d3e204355dea855b1cf7f61f9c6749ab/ts/services/backups/constants.std.ts#L7-L9): backup version and local format version are both 1.
- [JSONL encoder](https://github.com/signalapp/Signal-Desktop/blob/87c24f99d3e204355dea855b1cf7f61f9c6749ab/ts/services/backups/encoding.node.ts#L190-L234): first line is backup info; subsequent lines are rendered frames. Lines use libsignal's JSON serializer. Filtered or nonrenderable frames can be omitted upstream.
- [Desktop protobuf schema](https://github.com/signalapp/Signal-Desktop/blob/87c24f99d3e204355dea855b1cf7f61f9c6749ab/protos/Backups.proto): BackupInfo, Frame, ChatItem, StandardMessage, Text, BodyRange, Reaction, Quote and FilePointer.
- [libsignal v0.109.3, commit ed4fb2a9f2d5b531db2bc16ecf047533aad185f1](https://github.com/signalapp/libsignal/tree/ed4fb2a9f2d5b531db2bc16ecf047533aad185f1): the [JSON exporter](https://github.com/signalapp/libsignal/blob/ed4fb2a9f2d5b531db2bc16ecf047533aad185f1/rust/message-backup/src/json/exporter.rs), [sanitization implementation](https://github.com/signalapp/libsignal/blob/ed4fb2a9f2d5b531db2bc16ecf047533aad185f1/rust/message-backup/src/json/sanitize.rs) and [official JSON export tests](https://github.com/signalapp/libsignal/blob/ed4fb2a9f2d5b531db2bc16ecf047533aad185f1/node/ts/test/MessageBackupTest.ts#L331-L459) establish actual JSON framing and decimal strings for uint64 identifiers/timestamps.

## Profile facts and boundaries

| Aspect | Source-derived interpretation |
|---|---|
| metadata.json | Local format version is a JSON number, 1. |
| First main.jsonl line | Flat BackupInfo object, not a one-key Frame. The JSON protobuf serializer emits uint64 values as decimal strings. |
| Subsequent lines | Frame oneof object. Account, recipient, chat, chatItem, installed/hidden sticker packs, adHocCall, notificationProfile, chatFolder and favoriteStickerList are named frame variants. |
| Identity | Chat and Recipient IDs are local to the exported file. ChatItem has chatId and authorId, but no native message ID in this schema; a deterministic raw-record-scoped fallback is necessary. |
| Chronology | dateSent, dateReceived and dateServerSent are distinct source timestamp fields. No seconds-only conversion or floating-point identity. |
| Text | standardMessage.text.body is authoritative; ranges are UTF-16 code units and may refer to longText content. |
| Relations | revisions are ordered oldest to newest; quotes use targetSentTimestamp and authorId; reactions include emoji, authorId, sentTimestamp and sortOrder. |
| Media | FilePointer.locatorInfo.plaintextHash is distinct from encryptedDigest; size describes plaintext content. Exact file layout and actual exported hash encoding require additional media evidence before G03. |
| Privacy | The upstream sanitizer strips selected keys and filters expiring messages; view-once attachment data can be stripped. Upstream rendering errors and missing media can reduce export coverage. Completeness claims are limited to the supplied export. |
| Unsupported records | Preserve exact raw bytes and explicitly report uninterpreted payloads, including new oneof variants; never turn an unknown poll or event into a fabricated normal message. |

The fixture is deliberately small and source-shaped rather than a complete validator-approved backup. It uses synthetic numeric IDs, an account shell, two recipients, one chat, a standard message with reaction, a poll, and two additional frame names. It contains no private data, no cryptographic keys and no real contact identifiers. The test asserts only the selected legacy behavior. Real-world exporter conformance, full variant coverage, media layout, supported producer-version range and independent canonical fixtures still require validation.

## Official exporter golden fixture (additional compatibility corpus)

The actual Desktop plaintext pipeline at pinned v8.39.0 uses libsignal BackupJsonExporter, not a generic protobuf JSON serializer. Libsignal v0.109.3 commit ed4fb2a9f2d5b531db2bc16ecf047533aad185f1 contains the synthetic golden output `rust/message-backup/tests/res/canonical-backup.takeout-export.expected.jsonl` (Git blob 7699ca3074520c1c300f39fbc04660f56cea0b24), checked by the upstream `exporter_matches_known_output` Rust test against `canonical-backup.binproto`. It includes a deletedContact recipient not present in the Desktop source proto, and quote references to unavailable targets. The compatibility workflow reads the exact committed upstream bytes and verifies the raw-span ledger, interpretation, unresolved targets and safe projection. The fixture stays in the separate CI checkout; it is not copied into this project's repository or distribution. This evidence is the upstream producer's checked golden fixture, not a new run of the native producer or a live Desktop device export. Sanitization and omitted source data are upstream behavior; preservation cannot recover absent bytes.
