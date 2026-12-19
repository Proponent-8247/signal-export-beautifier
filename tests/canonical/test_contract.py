import hashlib
import io
import json
import unittest
from decimal import Decimal
from fixtures import (METADATA, MAIN, METADATA_SHA, MAIN_SHA, NAMESPACE,
                      EXPECTED_SPANS, EXPECTED_DISPOSITIONS)
from signal_export_beautifier.canonical import CanonicalReader, canonical_json, timestamp


class ContractTests(unittest.TestCase):
    def scan(self, metadata=METADATA, main=MAIN):
        reader = CanonicalReader(io.BytesIO(metadata), io.BytesIO(main))
        return reader, list(reader.records())

    def test_exact_inventory(self):
        self.assertEqual(hashlib.sha256(METADATA).hexdigest(), METADATA_SHA)
        self.assertEqual(hashlib.sha256(MAIN).hexdigest(), MAIN_SHA)
        reader, records = self.scan()
        self.assertEqual(reader.namespace, NAMESPACE)
        self.assertEqual([(r.raw.offset, r.raw.length, r.raw.sha256) for r in records[1:]],
                         list(EXPECTED_SPANS))
        self.assertEqual([r.raw.ordinal for r in records[1:]], list(range(1, 11)))
        self.assertEqual([r.disposition for r in records], list(EXPECTED_DISPOSITIONS))
        self.assertEqual(len({r.id for r in records}), 11)
        self.assertFalse(reader.summary.interpretation_complete)

    def test_exact_message_values(self):
        _, records = self.scan()
        a, b = records[5].payload, records[6].payload
        self.assertEqual(a["body"], "  a\r\n\0  ")
        self.assertEqual(a["body_ranges"], [{"start": 0, "length": 1, "style": "BOLD"}])
        self.assertEqual(a["sent"]["utc_ms"], "1700000000123")
        self.assertEqual(b["sent"]["utc_ms"], "1700000000456")
        self.assertEqual(a["received"]["utc_ms"], "0")
        self.assertNotEqual(a["entity_id"], b["entity_id"])
        self.assertEqual(a["reactions"][0]["sent"]["utc_ms"], "1700000000124")
        self.assertEqual(b["quote"]["target_sent"]["utc_ms"], "1700000000123")
        self.assertEqual(b["quote"]["resolution"], "unresolved")
        self.assertEqual(records[7].source["future"]["number"], Decimal("1.234567890123456789"))
        self.assertIn("1.234567890123456789", canonical_json(records[7]))

    def test_unsupported_version_never_interprets_frames(self):
        reader, records = self.scan(metadata=b'{"version":2}')
        self.assertTrue(all(r.disposition != "interpreted" for r in records))
        self.assertFalse(reader.summary.interpretation_complete)
        self.assertEqual(reader.profile,{"metadata_version":"integer:2","header_version":"decimal-string:1","supported":False})
        reader,_=self.scan(metadata=b'{"version":"PRIVATE_CANARY"}')
        self.assertEqual(reader.profile["metadata_version"],"other-string")
        self.assertNotIn("PRIVATE_CANARY",str(reader.profile))

    def test_missing_local_version_recovers_only_known_stream(self):
        for metadata in (b'{}',b'{"other":"PRIVATE_CANARY"}'):
            with self.subTest(metadata=metadata):
                reader,records=self.scan(metadata=metadata)
                self.assertEqual(reader.profile,{"metadata_version":"missing","header_version":"decimal-string:1",
                                                 "supported":False,"recoverable":True})
                self.assertEqual(records[0].disposition,"unsupported")
                self.assertEqual(records[0].diagnostics,("missing-metadata-version",))
                self.assertEqual(records[0].raw.sha256,hashlib.sha256(metadata).hexdigest())
                self.assertEqual(records[5].payload["body"],"  a\r\n\0  ")
                self.assertEqual(records[7].disposition,"retained-unknown")
                self.assertFalse(reader.summary.interpretation_complete)
                self.assertNotIn("PRIVATE_CANARY",str(reader.profile))
        for metadata,main in ((b'{"version":null}',MAIN),(b'{"version":2}',MAIN),
                              (b'{"version":"1"}',MAIN),(b'[]',MAIN),(b'{',MAIN),
                              (b'{}',MAIN.replace(b'"version":"1"',b'"version":"2"',1))):
            with self.subTest(metadata=metadata):
                reader,records=self.scan(metadata=metadata,main=main)
                self.assertFalse(reader.profile["supported"])
                self.assertNotIn("recoverable",reader.profile)
                self.assertTrue(all(record.payload is None for record in records))

    def test_optional_delivery_timestamp_preserves_primary_timestamp_requirement(self):
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"recipient":{"id":"2","contact":{"profileGivenName":"Synthetic"}}},
              {"chat":{"id":"3","recipientId":"2"}}]
        def record(status,date="1700000000001"):
            message={"chatId":"3","authorId":"1","outgoing":{"sendStatus":[status]},
                     "standardMessage":{"text":{"body":"synthetic"}}}
            if date is not None:
                message["dateSent"]=date
            _,records=self.scan(main=b"".join(json.dumps(row).encode()+b"\n" for row in [*rows,{"chatItem":message}]))
            return records[-1]
        missing=record({"recipientId":"2","sent":{}})
        self.assertEqual(missing.disposition,"interpreted")
        self.assertNotIn("invalid-or-missing-timestamp",missing.diagnostics)
        for value in (None,"bad",False,-1):
            invalid=record({"recipientId":"2","sent":{},"timestamp":value})
            self.assertIn("invalid-or-missing-timestamp",invalid.diagnostics)
        primary=record({"recipientId":"2","sent":{}},date=None)
        self.assertNotEqual(primary.disposition,"interpreted")

    def test_timestamp_units_and_invalid(self):
        self.assertEqual(timestamp({"dateSent": "0"}, "dateSent")["status"], "known")
        self.assertEqual(timestamp({}, "dateSent")["status"], "missing")
        for value in (False, None, -1, "1.0", "01", "18446744073709551616"):
            self.assertEqual(timestamp({"dateSent": value}, "dateSent")["status"], "invalid")
