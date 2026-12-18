import unittest

from fixtures import LINES
from test_relationships import frame, msg, scan
from signal_export_beautifier.relationships import RelationshipIndex
from signal_export_beautifier.projection import Projection, ProjectionPolicy


class EventAndPollTests(unittest.TestCase):
    def poll(self, voter="1"):
        message=msg("123","unused")["chatItem"]
        del message["standardMessage"]
        message["poll"]={"question":"Question", "options":[
            {"option":"Yes","votes":[{"voterId":voter,"voteCount":2}]},
            {"option":"No"}]}
        return {"chatItem":message}

    def test_poll_votes_are_typed_resolved_and_scoped(self):
        reader,records=scan(b"".join(LINES[:3])+frame(self.poll()))
        index=RelationshipIndex.build(reader.namespace,records)
        resolved=[index.resolve(r) for r in records]
        vote=resolved[-1].payload["poll"]["options"][0]["votes"][0]
        self.assertEqual(vote["voter_status"],"resolved")
        self.assertEqual(vote["vote_count"],2)
        self.assertEqual(resolved[-1].disposition,"interpreted")
        projection=Projection(lambda:iter(resolved),ProjectionPolicy(
            conversation_ids=(resolved[3].payload["entity_id"],)),source_complete=True)
        votes=list(projection.messages())[0]["poll"]["votes"]
        self.assertEqual(votes,[[{"recipient_id":"recipient-1","count":2}],[]])

    def test_missing_and_wrong_kind_voter_fail_closed(self):
        for voter,extra in (("99",b""),("3",frame({"recipient":{"id":"3","group":{}}}))):
            reader,records=scan(b"".join(LINES[:3])+extra+frame(self.poll(voter)))
            resolved=RelationshipIndex.build(reader.namespace,records).resolve(records[-1])
            self.assertEqual(resolved.disposition,"unsupported")
            self.assertIn(resolved.payload["poll"]["options"][0]["votes"][0]["voter_status"],
                          ("unresolved","invalid-kind"))

    def test_call_enum_and_event_fields(self):
        def update(kind,data):
            return frame({"chatItem":{"chatId":"2","authorId":"1","dateSent":"123",
                         "directionless":{},"updateMessage":{kind:data}}})
        _,records=scan(b"".join(LINES[:3])+update("individualCall",
            {"type":2,"state":3,"direction":1,"startedCallTimestamp":"123"}))
        e=records[-1].payload["event"]
        self.assertEqual((e["call_type"],e["state"],e["direction"]),("VIDEO_CALL","MISSED","INCOMING"))
        _,records=scan(b"".join(LINES[:3])+update("individualCall",{"state":999,"startedCallTimestamp":"123"}))
        self.assertEqual(records[-1].disposition,"unsupported")
        _,records=scan(b"".join(LINES[:3])+update("expirationTimerChange",{"expiresInMs":"0"}))
        self.assertEqual(records[-1].payload["event"]["details"],{"expiresInMs":"0"})
        self.assertEqual(records[-1].disposition,"interpreted")
