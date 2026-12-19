import io
import json
import unittest
from signal_export_beautifier.canonical import CanonicalReader, SourceChangedError, canonical_json
from signal_export_beautifier.relationships import RelationshipIndex
from fixtures import METADATA, LINES


def frame(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode() + b"\n"


def msg(sent, body, **extra):
    data = {"chatId": "2", "authorId": "1", "dateSent": sent, "outgoing": {},
            "standardMessage": {"text": {"body": body}}}
    data.update(extra)
    return {"chatItem": data}


def scan(main):
    reader = CanonicalReader(io.BytesIO(METADATA), io.BytesIO(main))
    records = list(reader.records())
    return reader, records


class Relationships(unittest.TestCase):
    def test_exact_quote_target_and_same_second_identity(self):
        reader, records = scan(b"".join(LINES[:6]))
        index = RelationshipIndex.build(reader.namespace, records)
        resolved = [index.resolve(r) for r in records]
        self.assertEqual(resolved[6].payload["quote"]["resolution"], "resolved")
        self.assertEqual(resolved[6].payload["quote"]["target_ref"], resolved[5].payload["entity_id"])
        self.assertNotEqual(resolved[6].payload["entity_id"], resolved[5].payload["entity_id"])
        self.assertEqual(resolved[5].payload["reactions"][0]["author_status"], "resolved")
        self.assertEqual(records[6].payload["quote"]["resolution"], "unresolved")

    def test_duplicate_recipient_and_conversation_never_choose(self):
        reader, records = scan(b"".join(LINES[:6]) + LINES[1] + LINES[2])
        index = RelationshipIndex.build(reader.namespace, records)
        resolved = [index.resolve(r) for r in records]
        self.assertEqual(resolved[5].payload["author_status"], "ambiguous")
        self.assertEqual(resolved[5].payload["conversation_status"], "ambiguous")
        self.assertIsNone(resolved[6].payload["quote"]["target_ref"])
        self.assertEqual(resolved[2].payload["identity_status"], "ambiguous")
        self.assertEqual(resolved[-1].disposition, "duplicate")

    def test_private_reply_cannot_resolve_ordinary_contact_as_group(self):
        base=b"".join(LINES[:3])
        base+=frame({"recipient":{"id":"3","contact":{}}})
        base+=frame({"chat":{"id":"4","recipientId":"3"}})
        base+=frame(msg("100","target",chatId="4"))
        reply=msg("101","reply")
        reply["chatItem"]["standardMessage"]["quote"]={"authorId":"1","targetSentTimestamp":"100",
                                                      "privateReplyGroupRecipientId":"3"}
        reader,records=scan(base+frame(reply))
        result=RelationshipIndex.build(reader.namespace,records).resolve(records[-1])
        self.assertEqual(result.disposition,"unsupported")
        self.assertIsNone(result.payload["quote"]["target_ref"])
        self.assertIn("quote-private-context-invalid-group",result.diagnostics)

    def test_ambiguous_quote_does_not_choose_first(self):
        reader, records = scan(b"".join(LINES[:6]) + LINES[4])
        index = RelationshipIndex.build(reader.namespace, records)
        quote = index.resolve(records[6]).payload["quote"]
        self.assertEqual(quote["resolution"], "ambiguous")
        self.assertIsNone(quote["target_ref"])

    def test_revision_media_and_reaction_preservation(self):
        pointer = {"pointer": {"fileName": "old.png", "contentType": "image/png",
                               "locatorInfo": {"size": 0, "plaintextHash": "synthetic"}}}
        revision = msg("1700000000001", "old")["chatItem"]
        revision["standardMessage"]["attachments"] = [pointer]
        current = msg("1700000000999", "new", revisions=[revision])
        reader, records = scan(b"".join(LINES[:3]) + frame(current))
        record = records[-1]
        nested = record.payload["revisions"][0]
        self.assertEqual(nested["body"], "old")
        self.assertEqual(nested["original_message_ref"], record.payload["entity_id"])
        self.assertEqual(nested["attachments"][0]["declared_size"], 0)
        self.assertEqual(nested["attachments"][0]["resolution"], "unresolved")
        self.assertEqual(nested["attachments"][0]["source"], pointer)

    def test_poll_is_not_a_standard_message(self):
        poll = msg("123", "unused")["chatItem"]
        del poll["standardMessage"]
        poll["poll"] = {"question": "Synthetic question?", "options": [{"option": "A"}, {"option": "B"}]}
        reader, records = scan(b"".join(LINES[:3]) + frame({"chatItem": poll}))
        p = records[-1].payload
        self.assertEqual(p["variant"], "poll")
        self.assertIsNone(p["body"])
        self.assertEqual(p["poll"]["question"], "Synthetic question?")

    def test_incomplete_and_mutated_streams_never_get_summary(self):
        stream = io.BytesIO(b"".join(LINES[:3]))
        reader = CanonicalReader(io.BytesIO(METADATA), stream)
        partial = reader.records()
        next(partial)
        with self.assertRaises(RuntimeError):
            _ = reader.summary
        partial.close()
        stream = io.BytesIO(b"".join(LINES[:3]))
        reader = CanonicalReader(io.BytesIO(METADATA), stream)
        stream.seek(0, 2)
        stream.write(b'{}')
        stream.seek(0)
        with self.assertRaises(SourceChangedError):
            list(reader.records())
        with self.assertRaises(RuntimeError):
            _ = reader.summary

    def test_reproducible_json_and_invalid_data(self):
        _, first = scan(b"".join(LINES[:6]) + b'{"future":"\\ud800"}\n' + b'{"future":NaN}\n')
        _, second = scan(b"".join(LINES[:6]) + b'{"future":"\\ud800"}\n' + b'{"future":NaN}\n')
        self.assertEqual([canonical_json(r) for r in first], [canonical_json(r) for r in second])
        self.assertEqual(first[-2].diagnostics, ("unpaired-surrogate",))
        self.assertEqual(first[-1].diagnostics, ("nonfinite-json-number",))
