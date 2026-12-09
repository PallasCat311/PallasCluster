import base64
import hashlib
import io
import socket
import struct
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
import render

class RenderTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'деталь.scad'
        self.src.write_text('cube(2);')
        self.dest=self.root/'result.stl'
        self.dest.write_bytes(b'old')

    def test_nested(self):
        (self.root/'lib').mkdir()
        (self.root/'lib/a.scad').write_text('use <../b.scad>')
        (self.root/'b.scad').write_text('import(file="mesh.stl");')
        (self.root/'mesh.stl').write_bytes(b'mesh')
        self.src.write_text('// include <absent>\ninclude <lib/a.scad>\n/* import("bad.stl"); */')
        self.assertEqual(list(render.project(self.src)),['деталь.scad','lib/a.scad','b.scad','mesh.stl'])

    def test_reject_unsafe_and_dynamic(self):
        for text in ['include <../escape.scad>','import(path);','include </etc/passwd>','use <missing.scad>']:
            self.src.write_text(text)
            with self.assertRaises(ValueError):
                render.project(self.src)

    def test_invalid_stl(self):
        for data in [b'',bytes(84),bytes(80)+struct.pack('<I',2)+bytes(50)]:
            f=io.BytesIO(data)
            f.seek(0,2)
            with self.assertRaises(ValueError):
                render.validate(f)

    def transfer(self,valid):
        data=bytes(80)+struct.pack('<I',1)+bytes(50)
        digest=hashlib.sha256(data if valid else b'corrupt').digest()
        @contextmanager
        def peer():
            a,b=socket.socketpair()
            def serve():
                with b,b.makefile('rb') as f:
                    assert f.readline()==b'SCAD2\n'
                    b.sendall(b'READY\n')
                    for _ in range(4):
                        f.readline()
                    b.sendall(b'DATA '+base64.b64encode(data)+b'\nHASH '+base64.b64encode(digest)+b'\nDONE T0s=\n')
            t=threading.Thread(target=serve,daemon=True)
            t.start()
            with a:
                yield a,None,8
            t.join(2)
        with patch.object(render.core,'channel',peer):
            render.render(self.src,self.dest,update=lambda _:None)
        self.assertEqual(self.dest.read_bytes(),data)

    def test_good_transfer(self):
        self.transfer(True)

    def test_bad_checksum_preserves_existing(self):
        with self.assertRaisesRegex(ValueError,'сумма'):
            self.transfer(False)
        self.assertEqual(self.dest.read_bytes(),b'old')
        self.assertEqual(len(list(self.root.iterdir())),2)
