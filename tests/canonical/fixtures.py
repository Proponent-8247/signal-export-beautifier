"""Synthetic byte vectors with independently frozen offsets and digests."""
METADATA = b'{"version":1}'
LINES = (
    b'{"version":"1","backupTimeMs":"0"}\r\n',
    b'{"recipient":{"id":"1","self":{}}}\n',
    b'{"chat":{"id":"2","recipientId":"1"}}\n',
    b'\n',
    b'{"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000123","outgoing":{"dateReceived":"0"},"standardMessage":{"text":{"body":"  a\\r\\n\\u0000  ","bodyRanges":[{"start":0,"length":1,"style":"BOLD"}]},"reactions":[{"emoji":"x","authorId":"1","sentTimestamp":"1700000000124"}]}}}\n',
    b'{"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000456","outgoing":{},"standardMessage":{"text":{"body":"second"},"quote":{"authorId":"1","targetSentTimestamp":"1700000000123"}}}}\n',
    b'{"future":{"number":1.234567890123456789}}\n',
    b'{"chat":{"id":"2","recipientId":"1"}}\n',
    b'{"x":{"k":1,"k":2}}\n',
    b'\xff',
)
MAIN = b"".join(LINES)
METADATA_SHA = "2430f1a2ad2982d0067885488a4c89e21ad1d7c83b115ba8f1b20acc88dfaea8"
MAIN_SHA = "d6baadf8990ebe0d5240d67dc4c45175865b47e0876c65513bf226712cd4a735"
NAMESPACE = "0e8525adb18f9fa2a713115f7cf8d76dacf177ac4fa19ab98e48780444ba6565"
EXPECTED_SPANS = (
    (0, 36, "ff15b3df7e74808296f3dbdf243020ec139cb104cc534b0bc5e447034f4284fb"),
    (36, 35, "660c6e6376e1886accc7d21444d125acdd676ee8deb0b7d3282a951039f3b9b1"),
    (71, 38, "6b81db054284af1bf8bee71744fc80497e6a287159ed6587fa98a26163ca912a"),
    (109, 1, "01ba4719c80b6fe911b091a7c05124b64eeece964e09c058ef8f9805daca546b"),
    (110, 284, "255f743aa2dc02706ba830105c1cb3ac13b6fa0663846d33b0d9b37acd415903"),
    (394, 192, "cc7f33b488bc430b711d1e14c8cf36c1af39f1d9ee1966594e7b00239d4bb680"),
    (586, 43, "99dd247c1c96944826a27b36c4b6fc59fa92bcf74294ce33e555085cf7ac33b5"),
    (629, 38, "6b81db054284af1bf8bee71744fc80497e6a287159ed6587fa98a26163ca912a"),
    (667, 20, "af0de171821ccb7c72331ee1922cfe901c8582e354677db2f2a583be3a59467e"),
    (687, 1, "a8100ae6aa1940d0b663bb31cd466142ebbdbd5187131b92d93818987832eb89"),
)
EXPECTED_DISPOSITIONS = (
    "interpreted", "interpreted", "interpreted", "interpreted", "blank",
    "interpreted", "interpreted", "retained-unknown", "duplicate",
    "malformed", "malformed",
)
