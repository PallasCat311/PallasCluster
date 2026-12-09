import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
import core

class Tests(unittest.TestCase):
    def test_native(self):
        self.assertGreater(core.local(1), 0)

    def test_pair(self):
        with tempfile.TemporaryDirectory() as d, patch.object(core,'HISTORY',Path(d)/'data'), patch.object(core,'phone',return_value=('Android',8,True)), patch.object(core,'remote',return_value=nullcontext((4,lambda n:2*n))), patch.object(core,'local',side_effect=lambda n:n):
            rows=[]
            r=core.run('both',5,threading.Event(),rows.append)
            self.assertEqual(len(rows),10)
            self.assertEqual(r['nodes']['phone']['multi'],[8]*5)
            self.assertEqual(core.history(),[r])
            stop=threading.Event()
            with self.assertRaises(InterruptedError):
                core.run('pc',5,stop,lambda _:stop.set())
            self.assertEqual(core.history(),[r])

    def test_disconnect(self):
        with tempfile.TemporaryDirectory() as d, patch.object(core,'HISTORY',Path(d)/'data'), patch.object(core,'phone',return_value=('Android',8,True)), patch.object(core,'remote',return_value=nullcontext((4,lambda n:float('nan')))):
            with self.assertRaises(ValueError):
                core.run('phone',5,threading.Event(),lambda _:None)
            self.assertEqual(core.history(),[])
