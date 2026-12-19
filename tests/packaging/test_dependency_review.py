"""Synthetic wheel coverage checks; never install or execute wheel code."""
import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

from dependency_review import locked_wheels, review_wheels


class WheelCoverage(unittest.TestCase):
    def test_every_hash_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            hashes=set()
            for platform in ("win_amd64","manylinux_2_28_x86_64"):
                path=root/f"greenlet-3.2.4-cp312-cp312-{platform}.whl"
                with zipfile.ZipFile(path,"w") as wheel:
                    wheel.writestr("greenlet-3.2.4.dist-info/METADATA",
                                   "Name: greenlet\nVersion: 3.2.4\nLicense: MIT\n")
                    wheel.writestr("platform.txt",platform)
                hashes.add(hashlib.sha256(path.read_bytes()).hexdigest())
            locks={"greenlet":("3.2.4",hashes,"test")}
            components,_,queries,review=review_wheels(root,locks)
            self.assertEqual(len(components),2)
            self.assertEqual(len({c["bom-ref"] for c in components}),2)
            self.assertEqual(queries,{("greenlet","3.2.4")})
            self.assertEqual(review,[])
            path.unlink()
            with self.assertRaisesRegex(ValueError,"incomplete dependency wheel inventory"):
                review_wheels(root,locks)

    def test_release_selection_is_exact_and_origin_checked(self):
        def entry(digest,filename):
            return {"digests":{"sha256":digest},"filename":filename,
                    "url":"https://files.pythonhosted.org/packages/"+filename,
                    "packagetype":"bdist_wheel","yanked":False}
        a,b="a"*64,"b"*64
        first=entry(a,"example-1-py3-none-any.whl")
        second=entry(b,"example-1-cp312-cp312-win_amd64.whl")
        self.assertEqual(set(locked_wheels({"urls":[first,second]}, {a,b})),{a,b})
        with self.assertRaises(ValueError):
            locked_wheels({"urls":[first]}, {a,b})
        with self.assertRaises(ValueError):
            locked_wheels({"urls":[first,first]}, {a})
        with self.assertRaises(ValueError):
            locked_wheels({"urls":[dict(first,url="https://example.com/"+first["filename"])]}, {a})
