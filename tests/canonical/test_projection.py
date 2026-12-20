import io
import unittest
from signal_export_beautifier.canonical import CanonicalReader, canonical_json
from signal_export_beautifier.relationships import RelationshipIndex
from signal_export_beautifier.projection import Projection, ProjectionPolicy, IncompleteProjection, conversation_sort_key
from fixtures import METADATA
from test_relationships import frame


def fixture():
    rows = [{"version": "1", "backupTimeMs": "0"},
            {"account": {"givenName": "OWNER_PRIVATE_CANARY", "profileKey": "SECRET_KEY_CANARY",
                         "accountSettings": {"readReceipts": True}}},
            {"recipient": {"id": "1", "self": {}}},
            {"recipient": {"id": "2", "contact": {"profileGivenName": "Selected",
                         "aci": "SELECTED_SERVICE_ID", "note": "PRIVATE_NOTE_CANARY"}}},
            {"recipient": {"id": "3", "contact": {"profileGivenName": "UNRELATED_ID_CANARY"}}},
            {"chat": {"id": "10", "recipientId": "2"}},
            {"chat": {"id": "20", "recipientId": "3"}},
            {"chatItem": {"chatId": "10", "authorId": "1", "dateSent": "100",
                         "outgoing": {}, "standardMessage": {"text": {"body": "selected text"},
                         "attachments": [{"pointer": {"fileName": "SECRET_FILENAME_CANARY",
                                      "locatorInfo": {"plaintextHash": "raw-secret"}}}]}}},
            {"chatItem": {"chatId": "20", "authorId": "3", "dateSent": "200",
                         "incoming": {}, "standardMessage": {"text": {"body": "UNRELATED_BODY_CANARY"}}}}]
    reader = CanonicalReader(io.BytesIO(METADATA), io.BytesIO(b"".join(frame(row) for row in rows)))
    records = list(reader.records())
    index = RelationshipIndex.build(reader.namespace, records)
    records = [index.resolve(record) for record in records]
    return reader.namespace, records


class ProjectionTests(unittest.TestCase):
    def test_conversation_sort_groups_call_links_and_keeps_exact_decimal_order(self):
        ids=["n:call-link:10","n:conversation:100","n:conversation:6",
             "n:call-link:2","n:conversation:1","n:conversation:25"]
        self.assertEqual(sorted(ids,key=conversation_sort_key),
                         ["n:conversation:1","n:conversation:6","n:conversation:25",
                          "n:conversation:100","n:call-link:2","n:call-link:10"])

    def test_scope_canaries_and_no_raw_namespace(self):
        namespace, records = fixture()
        view = Projection(lambda: iter(records), ProjectionPolicy((namespace + ":conversation:10",)),
                          source_complete=True)
        serial = canonical_json({"header": view.header, "chats": view.conversations,
                                 "recipients": view.recipients, "messages": list(view.messages())})
        for token in ("OWNER_PRIVATE_CANARY", "SECRET_KEY_CANARY", "SELECTED_SERVICE_ID",
                      "PRIVATE_NOTE_CANARY", "UNRELATED_ID_CANARY", "UNRELATED_BODY_CANARY",
                      "SECRET_FILENAME_CANARY", "raw-secret", namespace):
            self.assertNotIn(token, serial)
        self.assertIn("selected text", serial)
        self.assertIn('"label":"You"', serial)
        self.assertTrue(view.complete)
        self.assertEqual(view.blobs, {})

    def test_incomplete_source_strict_and_best_effort(self):
        namespace, records = fixture()
        selection = (namespace + ":conversation:10",)
        with self.assertRaises(IncompleteProjection):
            Projection(lambda: iter(records), ProjectionPolicy(selection), source_complete=False)
        view = Projection(lambda: iter(records), ProjectionPolicy(selection, best_effort=True),
                          source_complete=False)
        self.assertFalse(view.header["complete"])
        self.assertIn("source-not-fully-interpreted", view.header["warnings"])

    def test_media_opt_in_uses_only_verified_scoped_objects(self):
        namespace, records = fixture()
        selected = next(r for r in records if r.kind == "chatItem" and r.payload["chat_id"] == "10")
        entity = selected.payload["attachments"][0]["entity_id"]
        policy = ProjectionPolicy((namespace + ":conversation:10",), include_media=True)
        with self.assertRaises(IncompleteProjection):
            Projection(lambda: iter(records), policy, source_complete=True)
        view = Projection(lambda: iter(records), policy, source_complete=True,
                          media={entity: {"status": "resolved", "sha256": "a"*64,
                                          "size": 5, "signature": "unknown",
                                          "source_path": "PRIVATE_PATH_CANARY"},
                                 "unselected": {"status": "resolved", "sha256": "b"*64,
                                                "size": 2, "signature": "png"}})
        self.assertEqual(view.blobs, {"a"*64: (5, "unknown")})
        serialized = canonical_json(list(view.messages()))
        self.assertNotIn("PRIVATE_PATH_CANARY", serialized)
        self.assertNotIn("b"*64, serialized)

    def test_explicit_redaction_and_selection_validation(self):
        namespace, records = fixture()
        selection = (namespace + ":conversation:10",)
        view = Projection(lambda: iter(records), ProjectionPolicy(selection, redact_literals=("selected",)),
                          source_complete=True)
        self.assertEqual(list(view.messages())[0]["body"], "[redacted] text")
        with self.assertRaises(ValueError):
            ProjectionPolicy(selection, include_media=True, redact_literals=("selected",))
        with self.assertRaises(ValueError):
            Projection(lambda: iter(records), ProjectionPolicy((namespace + ":conversation:99",)),
                       source_complete=True)

    def test_numeric_formatting_normalized_without_text_changes(self):
        namespace,records=fixture()
        selected=next(r for r in records if r.kind=="chatItem" and r.payload["chat_id"]=="10")
        selected.payload["body_ranges"]=[{"start":0,"length":2,"style":1},
                                         {"start":2,"length":2,"style":"ITALIC"},
                                         {"start":4,"length":2,"style":3},
                                         {"start":6,"length":2,"style":4},
                                         {"start":8,"length":2,"style":5}]
        policy=ProjectionPolicy((namespace+":conversation:10",))
        row=list(Projection(lambda:iter(records),policy,source_complete=True).messages())[0]
        self.assertEqual(row["body"],"selected text")
        self.assertEqual([r["style"] for r in row["body_ranges"]],
                         ["BOLD","ITALIC","SPOILER","STRIKETHROUGH","MONOSPACE"])
        redacted=Projection(lambda:iter(records),ProjectionPolicy(policy.conversation_ids,
                            redact_literals=("selected",)),source_complete=True)
        self.assertEqual(list(redacted.messages())[0]["body_ranges"],[])

    def test_replay_mutation_invalidates_projection(self):
        namespace, records = fixture()
        view = Projection(lambda: iter(records), ProjectionPolicy((namespace + ":conversation:10",)),
                          source_complete=True)
        records.pop()
        with self.assertRaises(ValueError):
            list(view.messages())

    def test_private_viewer_scoped_profile_membership_and_audit(self):
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"recipient":{"id":"2","contact":{"aci":"member-id","profileGivenName":"Member",
                                                  "note":"PRIVATE_MEMBER_NOTE","profileKey":"SECRET_MEMBER_KEY"}}},
              {"recipient":{"id":"3","contact":{"profileGivenName":"UNRELATED_PROFILE"}}},
              {"recipient":{"id":"4","group":{"masterKey":"SECRET_GROUP_KEY","snapshot":{
                  "title":{"title":"Group"},"description":{"descriptionText":"Selected description"},
                  "members":[{"userId":"member-id","role":2,"labelString":"Admin"}]}}}},
              {"chat":{"id":"10","recipientId":"4","archived":True}},
              {"chatItem":{"chatId":"10","authorId":"1","dateSent":"123","outgoing":{},
                           "standardMessage":{"text":{"body":"selected"}}}}]
        reader=CanonicalReader(io.BytesIO(METADATA),io.BytesIO(b"".join(frame(r) for r in rows)))
        records=list(reader.records())
        index=RelationshipIndex.build(reader.namespace,records)
        records=[index.resolve(r) for r in records]
        selection=(reader.namespace+":conversation:10",)
        private=Projection(lambda:iter(records),ProjectionPolicy(selection,mode="private-viewer"),
                           source_complete=True)
        group=next(r for r in private.recipients if r["kind"]=="group")
        member=next(r for r in private.recipients if r["label"]=="Member")
        self.assertEqual(group["members"][0]["recipient_id"],member["id"])
        self.assertEqual(group["members"][0]["role"],"ADMINISTRATOR")
        self.assertEqual(member["profile"]["note"],"PRIVATE_MEMBER_NOTE")
        self.assertEqual(private.conversations[0]["settings"],{"archived":True})
        self.assertGreater(list(private.messages())[0]["audit"]["raw_length"],0)
        serial=canonical_json({"recipients":private.recipients,"messages":list(private.messages())})
        for canary in ("SECRET_MEMBER_KEY","SECRET_GROUP_KEY","UNRELATED_PROFILE","member-id",reader.namespace):
            self.assertNotIn(canary,serial)
        share=Projection(lambda:iter(records),ProjectionPolicy(selection),source_complete=True)
        serial=canonical_json({"recipients":share.recipients,"messages":list(share.messages())})
        self.assertNotIn("PRIVATE_MEMBER_NOTE",serial)
        self.assertNotIn("members",serial)
        self.assertNotIn("audit",serial)
