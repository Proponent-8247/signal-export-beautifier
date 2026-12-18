# Extensible archival architecture

Specification v1.0.0 | Status: adopted design target, implementation and verification pending
Baseline: af88b54a015017b5618c59f9d6d60d0cd2e39145

This specification governs the D3 migration from the single-file Signal Export Beautifier to an extensible modular monolith. It describes the target architecture, not capabilities already shipped.

## Scope

D3 delivers the modular application, supported Signal Desktop export adapter(s), lossless canonical records, secure verified media handling, explicit selection and sharing policies, provenance and integrity manifests, recoverable builds, portable HTML and machine-readable conversation exports, complete remediation of the baseline audit, scalable viewer and automated release gates. It includes incremental-processing foundations and safe reuse of unchanged content where independently validated. A full incremental import/merge feature is not necessary to declare D3 complete. Unsupported record types remain preserved in the private archival layer and explicitly reported; they must not be presented as successfully interpreted.

Future extensions, not D3 acceptance requirements: direct access to Signal databases or live devices, Android-specific importers, cross-device history reconciliation, retrieval of unavailable/deleted messages, GUI/TUI beyond the existing interaction model, PDF/CSV/Markdown exporters, encrypted portable container format, general third-party plugin loading, network hosting and multi-user access. Do not imply that Signal's source exports contain all messages or all metadata from every device.

## Design decisions

| ADR | Decision | Rationale |
|---|---|---|
| ADR-01 | One installable modular monolith with a CLI, not services | Local-first, portable and low operational overhead |
| ADR-02 | Raw, canonical, presentation and sharing layers are distinct | Display choices cannot mutate evidence; unknown fields remain recoverable |
| ADR-03 | Explicit versioned adapters and allowlisted plugin registration | Schema evolution without heuristic guessing or arbitrary code loading |
| ADR-04 | Exact timestamps and stable identities; unknown values remain unknown | Prevent false joins and fabricated chronology |
| ADR-05 | Verified content-addressed media and fail-closed resolution | Avoid wrong-file attribution and filesystem escape |
| ADR-06 | Private archival output and separate shareable derivatives | Avoid accidental disclosure of unrelated conversations or secret fields |
| ADR-07 | Transactional publication and independent verification | Preserve valid archives during interruption or failed builds |
| ADR-08 | Standard-library-first Python; optional indexed store; static viewer | No runtime daemon or externally managed database; portable offline operation |
| ADR-09 | Separate frontend source files; deterministic offline browser bundle | Preserve file:// opening without relying on browser ES-module fetching |
| ADR-10 | Characterize before moving behavior; fix defects explicitly | Smaller reviewable changes and reproducible regressions |
| ADR-11 | Versioned contracts; deterministic cache keys and reconciliation | Enable safe incremental processing and later adapters |
| ADR-12 | No release until independent acceptance gates pass | Security, correctness and compatibility precede convenience |

## Target module ownership

```text
src/signal_export_beautifier/
  __init__.py
  __main__.py             entrypoint only
  cli.py                  argument parsing, exit codes and user output
  config.py               validated configuration and policy inputs
  application/            build/verify/export orchestration; lifecycle
  models/                 versioned immutable or validated domain types
  importers/              adapter protocol, registry, Signal Desktop schemas
  messages/               exact text, timestamps, revisions, quotes, reactions, events
  recipients/             recipient identities, aliases, membership
  media/                  secure reads, hashing, resolution, content store
  privacy/                selection, redaction, derivative validation
  integrity/              manifest, provenance, independent verification
  archive/                layout, staging, transactions, recovery, index/cache
  exporters/              versioned exporter interface, HTML, JSON/JSONL
  ui/                     optional terminal presentation and prompts
  resources/              HTML/CSS/JS source and packaged viewer assets
tests/
  unit/ contract/ integration/ security/ regression/ browser/ performance/
  fixtures/               synthetic or explicitly sanitized distributable inputs
docs/architecture/
```

The module names are suggested boundaries, not a requirement to create empty packages. Dependency direction: CLI/UI -> application orchestration -> adapter/domain/media/privacy/integrity/export interfaces. Domain models do not import CLI, UI, archive layout, or browser code. Importers produce records; exporters consume a versioned view; privacy policy runs before derivative serialization. Domain code must not perform arbitrary filesystem/network operations. Archive and media storage own filesystem I/O. Avoid bidirectional imports and global mutable state. Keep legacy entrypoint as a thin shim where practical.

## Data flow

1. Read-only source acquisition and inventory. Establish input identity, supported adapter/schema and raw record references, recording bytes and hashes.
2. Validate, parse and canonicalize. Maintain source-to-canonical mapping, per-record disposition and diagnostics. Do not discard original content.
3. Resolve identity, chronology, relationships and media against explicit schema and trusted indices. Preserve unresolved references.
4. Store independently verifiable private archival data with exact provenance. A local derived index may be rebuilt and is not authoritative.
5. Create an explicit projection using a purpose-specific selection/redaction policy. Never copy the private package wholesale into a shareable export.
6. Render portable HTML or machine-readable derivatives with appropriate asset scope, auditability and deterministic ordering.
7. Validate staged outputs, publish safely, retain recovery information outside the archive payload, and independently verify.

Raw/private archives may contain cryptographic key material and other sensitive data present in the input. They must be treated differently from viewer exports. A hash demonstrates integrity relative to a trusted manifest; it does not prove message authorship, authenticity of Signal data or legal admissibility.

## Normative documents

- [Constraints](constraints.md): binding requirements and identifiers.
- [Contracts](contracts.md): adapter, domain, media, privacy, persistence, export and manifest interfaces.
- [Verification](verification.md): acceptance gates, evidence and performance budgets.

Changes to these decisions require a documented rationale, compatibility impact and explicit review before implementation. Requirements use MUST/SHOULD language; all MUST requirements are release gates unless an explicitly approved versioned exception is recorded.
