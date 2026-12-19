import io
import unittest
from fixtures import METADATA, LINES
from test_relationships import frame, msg, scan
from signal_export_beautifier.canonical import CanonicalReader
from signal_export_beautifier.relationships import RelationshipIndex


class DomainCoverageTests(unittest.TestCase):
    def test_account_contact_group_and_exact_service_ids(self):
        data = b"".join(LINES[:1]) + frame({"account": {"givenName": "Synthetic",
                    "accountSettings": {"readReceipts": False, "preferredReactionEmoji": ["x"]}}})
        data += frame({"recipient": {"id": "1", "contact": {"aci": "synthetic-aci",
                    "profileGivenName": "One", "profileFamilyName": "Test",
                    "nickname": {"given": "Alias"}, "e164": "123"}}})
        data += frame({"recipient": {"id": "3", "group": {"snapshot": {"title": {"title": "Group"},
                    "members": [{"userId": "synthetic-aci", "role": "DEFAULT"}]}}}})
        data += frame({"chat": {"id": "2", "recipientId": "3", "archived": False}})
        reader, records = scan(data)
        self.assertTrue(reader.summary.interpretation_complete)
        self.assertEqual(records[2].payload["profile"]["accountSettings"]["readReceipts"], False)
        self.assertEqual(records[3].payload["profile"]["aci"], "synthetic-aci")
        self.assertEqual(records[4].payload["profile"]["snapshot"]["title"], "Group")

    def test_send_status_and_call_fields(self):
        item = msg("18446744073709551615", "x", outgoing={"sendStatus": [
            {"recipientId": "1", "timestamp": "123", "delivered": {"sealedSender": False}}]})
        call = {"chatItem": {"chatId": "2", "authorId": "1", "dateSent": "123",
                           "directionless": {}, "updateMessage": {"individualCall": {
                           "callId": "5", "type": "AUDIO_CALL", "direction": "INCOMING",
                           "state": "MISSED", "startedCallTimestamp": "123"}}}}
        reader, records = scan(b"".join(LINES[:3]) + frame(item) + frame(call))
        index = RelationshipIndex.build(reader.namespace, records)
        first = index.resolve(records[-2]).payload
        self.assertEqual(first["sent"]["utc_ms"], "18446744073709551615")
        self.assertEqual(first["send_statuses"][0]["recipient_status"], "resolved")
        self.assertEqual(first["send_statuses"][0]["state"], "delivered")
        self.assertEqual(records[-1].payload["event"]["state"], "MISSED")

    def test_large_exact_body_and_no_fixed_attachment_reaction_cap(self):
        text = "a" * 512 + "  \u202e\U0001f600\r\n\0"
        item = msg("123", text)
        payload = item["chatItem"]["standardMessage"]
        payload["attachments"] = [{"pointer": {"fileName": f"{n}.bin"}} for n in range(250)]
        payload["reactions"] = [{"emoji": "x", "authorId": "1", "sentTimestamp": str(n)}
                                for n in range(250)]
        _, records = scan(b"".join(LINES[:3]) + frame(item))
        message = records[-1].payload
        self.assertEqual(message["body"], text)
        self.assertEqual(len(message["attachments"]), 250)
        self.assertEqual(len(message["reactions"]), 250)
        self.assertEqual(len({v["entity_id"] for v in message["attachments"]}), 250)

    def test_invalid_types_and_future_fields_not_complete(self):
        item = msg("123", "x")
        item["chatItem"]["standardMessage"]["future"] = {}
        reader, records = scan(b"".join(LINES[:3]) + frame(item))
        self.assertEqual(records[-1].disposition, "unsupported")
        self.assertFalse(reader.summary.interpretation_complete)
        item["chatItem"]["outgoing"]["read"] = "false"
        _, records = scan(b"".join(LINES[:3]) + frame(item))
        self.assertEqual(records[-1].disposition, "malformed")

    def test_recognized_nested_fields_do_not_bypass_validation(self):
        item=msg("123","text")
        item["chatItem"]["standardMessage"]["attachments"]=[{"pointer":{"width":"invalid"}}]
        _,records=scan(b"".join(LINES[:3])+frame(item))
        self.assertEqual(records[-1].disposition,"malformed")
        item["chatItem"]["standardMessage"]["attachments"]=[{"pointer":{},"wasDownloaded":"false"}]
        _,records=scan(b"".join(LINES[:3])+frame(item))
        self.assertEqual(records[-1].disposition,"malformed")
        _,records=scan(b"".join(LINES[:3])+frame({"recipient":{"id":"9","contact":{"visibility":"FUTURE_UNKNOWN"}}}))
        self.assertEqual(records[-1].disposition,"unsupported")
        self.assertIn("unsupported-enum-value",records[-1].diagnostics)
        item=msg("123","text",outgoing={"sendStatus":[{"recipientId":"1","timestamp":"1",
                                                      "delivered":{"sealedSender":"false"}}]})
        _,records=scan(b"".join(LINES[:3])+frame(item))
        self.assertEqual(records[-1].disposition,"malformed")
        _,records=scan(frame({"version":"1","currentAppVersion":[]}))
        self.assertEqual(records[-1].disposition,"malformed")

    def test_path_hash_and_unbounded_utf16_ranges_are_preserved(self):
        body="C:\\synthetic\\test.bin\r\n"+("a"*64)+"\r\n  "+("\U0001f600"*400)+"\n"
        item=msg("123",body)
        ranges=[{"start":i,"length":1,"style":"BOLD"} for i in range(350)]
        item["chatItem"]["standardMessage"]["text"]["bodyRanges"]=ranges
        _,records=scan(b"".join(LINES[:3])+frame(item))
        payload=records[-1].payload
        self.assertEqual(payload["body"],body)
        self.assertEqual(payload["body_ranges"],ranges)
        self.assertEqual(payload["body_range_unit"],"utf16-code-unit")

    def test_group_membership_states_and_access_fields(self):
        import base64
        aci=base64.b64encode(bytes(range(16))).decode()
        pni=base64.b64encode(bytes(range(16,32))).decode()
        service=base64.b64encode(b"\x01"+bytes(range(16,32))).decode()
        data=b"".join(LINES[:1])+frame({"recipient":{"id":"1","contact":{"aci":aci}}})
        data+=frame({"recipient":{"id":"3","contact":{"pni":pni}}})
        group={"title":{"title":"Synthetic group"},"members":[{"userId":aci,"role":2,"joinedAtVersion":4}],
               "membersPendingProfileKey":[{"member":{"userId":service,"role":1},"addedByUserId":aci,"timestamp":"123"}],
               "membersPendingAdminApproval":[{"userId":aci,"timestamp":"124"}],
               "membersBanned":[{"userId":service,"timestamp":"125"}],
               "accessControl":{"members":2,"attributes":"ADMINISTRATOR"},
               "disappearingMessagesTimer":{"disappearingMessagesDuration":60}}
        data+=frame({"recipient":{"id":"4","group":{"snapshot":group}}})
        reader,records=scan(data)
        result=RelationshipIndex.build(reader.namespace,records).resolve(records[-1])
        self.assertEqual(result.disposition,"interpreted")
        snapshot=result.payload["profile"]["snapshot"]
        self.assertEqual(snapshot["members"][0]["recipient_ref"],reader.namespace+":recipient:1")
        self.assertEqual(snapshot["membersPendingProfileKey"][0]["member"]["recipient_ref"],reader.namespace+":recipient:3")
        self.assertEqual(snapshot["membersPendingProfileKey"][0]["inviter_ref"],reader.namespace+":recipient:1")
        self.assertEqual(snapshot["membersBanned"][0]["recipient_status"],"resolved")
        self.assertEqual(snapshot["accessControl"]["members"],"MEMBER")
        self.assertEqual(snapshot["disappearingMessagesTimer"]["disappearingMessagesDuration"],60)
