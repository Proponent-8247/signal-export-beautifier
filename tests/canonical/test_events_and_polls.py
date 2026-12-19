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


    def test_group_event_roles_exact_and_private(self):
        data=b"".join(LINES[:3])
        data+=frame({"recipient":{"id":"4","contact":{"aci":"actor-secret-1","profileGivenName":"Actor"}}})
        data+=frame({"recipient":{"id":"5","contact":{"aci":"member-secret-2","profileGivenName":"Member"}}})
        data+=frame({"chatItem":{"chatId":"2","authorId":"1","dateSent":"123",
                     "directionless":{},"updateMessage":{"groupChange":{"updates":[
                       {"groupMemberRemovedUpdate":{"removerAci":"actor-secret-1","removedAci":"member-secret-2","deleteData":False}}
                     ]}}}})
        reader,records=scan(data)
        index=RelationshipIndex.build(reader.namespace,records)
        resolved=[index.resolve(r) for r in records]
        event=resolved[-1].payload["event"]["updates"][0]
        self.assertEqual(resolved[-1].disposition,"interpreted")
        self.assertEqual(event["details"],{"deleteData":False})
        self.assertEqual([a["role"] for a in event["actors"]],["removerAci","removedAci"])
        self.assertEqual([a["recipient_status"] for a in event["actors"]],["resolved","resolved"])
        projection=Projection(lambda:iter(resolved),ProjectionPolicy(
            conversation_ids=(resolved[3].payload["entity_id"],)),source_complete=True)
        message=list(projection.messages())[0]
        self.assertNotIn("actor-secret-1",str(message))
        self.assertEqual(message["event"]["updates"][0]["details"],{"deleteData":False})
        self.assertEqual(message["event"]["updates"][0]["actors"],[
            {"role":"removerAci","recipient_id":"recipient-2"},
            {"role":"removedAci","recipient_id":"recipient-3"}])
        # A duplicate service identity must not choose the first participant.
        reader,records=scan(data+frame({"recipient":{"id":"6","contact":{"aci":"actor-secret-1"}}}))
        result=RelationshipIndex.build(reader.namespace,records).resolve(records[-2])
        self.assertEqual(result.disposition,"unsupported")
        self.assertEqual(result.payload["event"]["updates"][0]["actors"][0]["recipient_status"],"ambiguous")


    def test_event_index_independent_of_mapping_order(self):
        from signal_export_beautifier.derivative_format import search_entry
        event={"type":"individualCall","direction":"INCOMING","call_type":"VIDEO_CALL","state":"MISSED"}
        message={"id":"message-1","conversation_id":"chat-1","author_id":"recipient-1",
                 "sent":{"utc_ms":"123"},"variant":"updateMessage","body":None,"quote":None,
                 "attachments":[],"reactions":[],"revisions":[],"event":event}
        expected=search_entry(message,0,0,{"recipient-1":"A"})
        message["event"]=dict(sorted(event.items()))
        self.assertEqual(expected,search_entry(message,0,0,{"recipient-1":"A"}))
        self.assertIn("VIDEO_CALL",expected["text"])

    def test_pin_and_poll_termination_exact_targets(self):
        base=b"".join(LINES[:3])+frame(self.poll())
        def update(kind,value,sent):
            return frame({"chatItem":{"chatId":"2","authorId":"1","dateSent":sent,
                         "directionless":{},"updateMessage":{kind:value}}})
        pin=update("pinMessage",{"targetSentTimestamp":"123","authorId":"1"},"124")
        close=update("pollTerminate",{"targetSentTimestamp":"123","question":"Question"},"125")
        reader,records=scan(base+pin+close)
        index=RelationshipIndex.build(reader.namespace,records)
        resolved=[index.resolve(r) for r in records]
        target=resolved[-3].payload["entity_id"]
        for event in resolved[-2:]:
            self.assertEqual(event.disposition,"interpreted")
            self.assertEqual(event.payload["event"]["target_ref"],target)
        projection=Projection(lambda:iter(resolved),ProjectionPolicy(
            conversation_ids=(resolved[3].payload["entity_id"],)),source_complete=True)
        messages=list(projection.messages())
        self.assertEqual(messages[-1]["event"]["target_id"],messages[0]["id"])
        self.assertEqual(messages[-2]["event"]["target_id"],messages[0]["id"])
        self.assertEqual(messages[-1]["event"]["details"],{"question":"Question"})
        reader,records=scan(base+frame(self.poll())+close)
        event=RelationshipIndex.build(reader.namespace,records).resolve(records[-1])
        self.assertEqual(event.disposition,"unsupported")
        self.assertEqual(event.payload["event"]["target_status"],"ambiguous")

    def test_pin_expiry_and_future_group_access_level(self):
        value=msg("123","text")
        value["chatItem"]["pinDetails"]={"pinnedAtTimestamp":"124","pinNeverExpires":True}
        _,records=scan(b"".join(LINES[:3])+frame(value))
        self.assertEqual(records[-1].payload["pin_details"]["pinned"]["utc_ms"],"124")
        self.assertTrue(records[-1].payload["pin_details"]["never_expires"])
        value["chatItem"]["pinDetails"]["pinExpiresAtTimestamp"]="125"
        _,records=scan(b"".join(LINES[:3])+frame(value))
        self.assertEqual(records[-1].disposition,"malformed")
        _,records=scan(b"".join(LINES[:3])+frame({"chatItem":{
            "chatId":"2","authorId":"1","dateSent":"123","directionless":{},
            "updateMessage":{"groupChange":{"updates":[
                {"groupMembershipAccessLevelChangeUpdate":{"accessLevel":99}}
            ]}}}}))
        self.assertEqual(records[-1].disposition,"unsupported")

    def test_standalone_call_native_identity_and_service_id_resolution(self):
        import base64
        aci=base64.b64encode(bytes(range(16))).decode()
        pni=base64.b64encode(bytes(range(16,32))).decode()
        service=base64.b64encode(b"\x01"+bytes(range(16,32))).decode()
        base=b"".join(LINES[:3])+frame({"recipient":{"id":"4","callLink":{"name":"Scoped call"}}})
        base+=frame({"recipient":{"id":"5","contact":{"aci":aci,"pni":pni}}})
        call={"adHocCall":{"callId":"9","recipientId":"4","state":1,"callTimestamp":"123"}}
        group=msg("124","unused")
        del group["chatItem"]["standardMessage"]
        group["chatItem"]["updateMessage"]={"groupChange":{"updates":[
            {"selfInvitedOtherUserToGroupUpdate":{"inviteeServiceId":service}}]}}
        reader,records=scan(base+frame(call)+frame(group))
        index=RelationshipIndex.build(reader.namespace,records)
        resolved=[index.resolve(r) for r in records]
        self.assertEqual(resolved[-2].disposition,"interpreted")
        self.assertEqual(resolved[-2].payload["state"],"GENERIC")
        self.assertEqual(resolved[-1].payload["event"]["updates"][0]["actors"][0]["recipient_status"],"resolved")
        selection=reader.namespace+":call-link:4"
        view=Projection(lambda:iter(resolved),ProjectionPolicy((selection,)),source_complete=True)
        self.assertEqual(view.conversations[0]["title"],"Scoped call")
        row=list(view.messages())[0]
        self.assertEqual(row["variant"],"adHocCall")
        self.assertIsNone(row["author_id"])
        self.assertEqual(row["sent"]["utc_ms"],"123")
        reader,records=scan(base+frame(call)+frame(call))
        index=RelationshipIndex.build(reader.namespace,records)
        self.assertTrue(all(index.resolve(r).disposition=="unsupported" for r in records[-2:]))
        call["adHocCall"]["recipientId"]="1"
        reader,records=scan(base+frame(call))
        self.assertEqual(RelationshipIndex.build(reader.namespace,records).resolve(records[-1]).payload["recipient_status"],"invalid-kind")
