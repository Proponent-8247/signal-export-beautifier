"""Synthetic byte-level fixtures. No data originates from Signal users.

These are deliberately constructed legacy-parser inputs, not evidence of
compatibility with a particular released Signal Desktop exporter.
"""
from hashlib import sha256
from pathlib import Path

FIXTURES = {
    "metadata.json": b'{}\n',
    "nominal.jsonl": (
        b'{"chat":{"id":"c1"}}\n'
        b'{"chat":{"id":"c2"}}\n'
        b'{"chatItem":{"id":"m1","chatId":"c1","dateSent":1700000000123,"standardMessage":{"text":{"body":"Synthetic hello"}}}}\n'
        b'{"chatItem":{"id":"m2","chatId":"c2","dateSent":1700000000456,"standardMessage":{"text":{"body":"Synthetic other"}}}}\n'
    ),
    "mixed.jsonl": (
        b'{"chat":{"id":"c1"}}\r\n'
        b'\r\n'
        b'{"future":{"value":"SYNTHETIC_UNKNOWN"}}\n'
        b'{"broken":"SYNTHETIC_MALFORMED"\n'
        b'{"chat":{"id":"c1","title":"replacement"}}\n'
        b'{"chat":{"id":"c2"},"recipient":{"id":"r2"}}\n'
        b'{"chat":{"id":"c3","id":"c4"}}\n'
        b'null\n'
        b'{"chatItem":{"id":"m3","chatId":"c1","dateSent":1700000000789,"standardMessage":{"text":{"body":"  text\\r\\nline\\u0000  "}}}}'
    ),
    "invalid.jsonl": b'{"chat":{"id":"c1"}}\n\xff\n',
    "bom.jsonl": b'\xef\xbb\xbf{"chat":{"id":"c1"}}\n',
    "media.bin": b'SYNTHETIC MEDIA\n',
}

# Frozen expected byte lengths, physical line counts, and SHA-256 digests.
# Do not regenerate these values as part of the test.
EXPECTED = {
    "metadata.json": (3, 1, "ca3d163bab055381827226140568f3bef7eaac187cebd76878e0b63e9e442356"),
    "nominal.jsonl": (278, 4, "3929942600cc971790bf19ed8a8ac112e8b97734cc92ef6875db4595204a5714"),
    "mixed.jsonl": (345, 9, "224c407a5c333357b8ea11bbc2bda35cd9ce6ba39e9aaeb12f86e43aa0f9870b"),
    "invalid.jsonl": (23, 2, "bab61c42413af7b21de16546a90bc785c5445ff01b299b603557e0dfdeb1a2ae"),
    "bom.jsonl": (24, 1, "83a68d82fa715ac6f9368184b17f7fe8fb3c51c0b9e65ad8e9825e3d54c132b0"),
    "media.bin": (16, 1, "ea06a468cfff1cb9d9e0f68afc461a72ac6ea604086687984178b62b00d32355"),
}


def write_export(root: Path, profile: str = "nominal") -> Path:
    root.mkdir(parents=True, exist_ok=False)
    (root / "files").mkdir()
    (root / "metadata.json").write_bytes(FIXTURES["metadata.json"])
    (root / "main.jsonl").write_bytes(FIXTURES[profile + ".jsonl"])
    (root / "files" / "media.bin").write_bytes(FIXTURES["media.bin"])
    return root


def verify_fixture_bytes() -> None:
    if set(FIXTURES) != set(EXPECTED):
        raise AssertionError("fixture inventory mismatch")
    for name, data in FIXTURES.items():
        actual = (len(data), len(data.splitlines()), sha256(data).hexdigest())
        if actual != EXPECTED[name]:
            raise AssertionError(f"fixture identity mismatch: {name}")
