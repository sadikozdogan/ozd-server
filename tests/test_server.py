# SPDX-License-Identifier: GPL-2.0-or-later
import unittest, tempfile, pathlib, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import server
class Tests(unittest.TestCase):
    def test_domain(self):
        self.assertEqual(server.domain('EXAMPLE.COM.'),'example.com')
        for value in ['../a','a;evil.com','a..com','-a.com','localhost','a.com\nfoo']:
            with self.assertRaises(ValueError): server.domain(value)
    def test_write(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'file'; server.write(p,'hello',0o600)
            self.assertEqual(p.read_text(),'hello'); self.assertEqual(p.stat().st_mode & 0o777,0o600)
