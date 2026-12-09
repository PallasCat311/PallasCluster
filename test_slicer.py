import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET
import slicer as s

EXAMPLE=s.core.ROOT/'examples/two-plates.3mf'
CODE=b'; total layer number: 1\n; CHANGE_LAYER\n; EXECUTABLE_BLOCK_END\n'

class Slicing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest=Path(tmp.name)/'results'
        self.stop=threading.Event()
        patcher=patch.object(s,'prepare')
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake(self,src,i,path,stop,update):
        path.write_bytes(CODE)
        return dict(index=i,slice_info=dict(outside=False,weight='1',filaments=[dict(id=1)],objects=[],warnings=[]))

    def run_job(self,**kwargs):
        return s.run([EXAMPLE],self.dest,stop=self.stop,update=lambda _:None,**kwargs)

    def test_parallel(self):
        barrier=threading.Barrier(2,timeout=4)
        def worker(*args):
            barrier.wait()
            return self.fake(*args)
        before=EXAMPLE.read_bytes()
        with patch.object(s,'local',worker),patch.object(s,'mobile',worker):
            self.run_job()
        self.assertEqual(before,EXAMPLE.read_bytes())
        out=next(self.dest.iterdir())
        rows=json.loads((out/'report.json').read_text())['plates']
        self.assertEqual({v['device'] for v in rows.values()},{'phone','pc'})
        with zipfile.ZipFile(out/'result.gcode.3mf') as z:
            self.assertEqual(len(ET.fromstring(z.read(s.INFO)).findall('plate')),2)
            for i in (1,2):
                n=f'Metadata/plate_{i}.gcode'
                self.assertEqual(z.read(n),CODE)
                self.assertEqual(z.read(n+'.md5').decode(),hashlib.md5(CODE).hexdigest().upper())

    def test_manual_skip(self):
        with patch.object(s,'local',self.fake),patch.object(s,'mobile') as phone:
            self.run_job(assign={(0,1):'skip',(0,2):'pc'})
            phone.assert_not_called()
        out=next(self.dest.iterdir())
        self.assertFalse((out/'plate_1.gcode').exists())
        self.assertTrue((out/'plate_2.gcode').exists())

    def test_invalid_result(self):
        p=self.dest
        p.write_bytes(CODE[:-10])
        with self.assertRaises(ValueError):
            s.gcode_info(p,dict(index=1,slice_info=dict(outside=False,filaments=[{}])),1)

    def test_cancel(self):
        self.stop.set()
        with self.assertRaises(InterruptedError):self.run_job()
        self.assertFalse(self.dest.exists())

    def test_memory_error_identifies_original_source(self):
        for mode,engine in [('phone','mobile'),('pc','local')]:
            with self.subTest(mode=mode),patch.object(s,engine,side_effect=RuntimeError('Error: std::bad_alloc')):
                self.stop.clear()
                with self.assertRaisesRegex(s.SliceMemoryError,'4 ГиБ') as error:
                    s.run(iter([EXAMPLE,EXAMPLE]),self.dest,stop=self.stop,update=lambda _:None,
                          assign={(0,1):'skip',(0,2):mode,(1,1):'skip',(1,2):'skip'})
                self.assertEqual(error.exception.source,EXAMPLE)
                self.assertEqual(error.exception.plate,2)
                self.assertIn('std::bad_alloc',str(error.exception))
                self.assertFalse(self.dest.exists())

    def test_failure_is_atomic(self):
        with patch.object(s,'local',self.fake),patch.object(s,'mobile',side_effect=IOError('USB')):
            with self.assertRaises(IOError):
                self.run_job(assign={(0,1):'phone',(0,2):'pc'})
        self.assertFalse(self.dest.exists())

    def test_no_overwrite(self):
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):self.run_job()
