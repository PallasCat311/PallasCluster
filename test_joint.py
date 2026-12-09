"""Planner and end-to-end assembly tests. The phone substitute runs OpenSCAD locally."""
import collections
import math
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import joint
from split_csg import split, Unsplittable


class Planning(unittest.TestCase):
    def test_share_and_loop(self):
        tree='group(){'+' '.join(f'cube(size=[{i},2,3]);' for i in range(1,9))+'}'
        for target,n in [(25,2),(50,4),(75,6)]:
            plan=split(tree,target)
            self.assertEqual(plan.phone_count,n)
            self.assertEqual(plan.pc_count,8-n)
            for i in range(1,9):
                self.assertEqual((plan.pc+plan.phone).count(f'[{i},2,3]'),1)

    def test_difference_order(self):
        tree='difference(){sphere($fn=120,r=12); cylinder(h=30,r=3);}'
        p=split(tree,80)
        self.assertTrue(p.phone_first)
        self.assertIn('sphere',p.phone)
        self.assertIn('cylinder',p.pc)

    def test_preserve_transform_and_quoted_symbols(self):
        p=split('multmatrix(m=[]) { intersection(){import(file="x;{y}.stl", timestamp=8);cube();} }')
        self.assertEqual(p.op,'intersection')
        self.assertIn('multmatrix',p.pc)
        self.assertIn('multmatrix',p.phone)
        self.assertIn('x;{y}.stl',p.pc+p.phone)
        self.assertNotIn('timestamp',p.pc+p.phone)

    def test_keep_extrusion_intact(self):
        p=split('union(){linear_extrude(height=4){difference(){square();circle();}}cube();}')
        self.assertEqual(p.pc_count+p.phone_count,2)
        self.assertIn('square',p.pc if 'circle' in p.pc else p.phone)

    def test_unsupported(self):
        for tree in ['sphere();','linear_extrude(){square();circle();}',
                     '%cube();cube();','union(){cube();','']:
            with self.assertRaises(Unsplittable):
                split(tree)


def verify_mesh(path):
    data=path.read_bytes()
    edges=collections.Counter()
    volume=0
    for row in struct.iter_unpack('<12fH',data[84:]):
        a,b,c=row[3:6],row[6:9],row[9:12]
        edges.update(((a,b),(b,c),(c,a)))
        volume+=sum(a[i]*(b[i-2]*c[i-1]-b[i-1]*c[i-2]) for i in range(3))/6
    if not all(n==1 and edges[y,x]==1 for (x,y),n in edges.items()):
        raise AssertionError('open or non-manifold mesh')
    return volume


class Assembly(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src=Path(tmp.name)/'model.scad'
        self.dest=self.src.with_suffix('.stl')
        self.dest.write_bytes(b'old')

    @staticmethod
    def phone(src,dest,stop,update,root):
        return joint.local(src,dest,stop)

    def test_operations(self):
        for op,volume in [('union',12),('difference',4),('intersection',4),('hull',12)]:
            with self.subTest(op=op),patch.object(joint.render,'render',self.phone):
                self.src.write_text(op+'(){cube(2);translate([1,0,0])cube(2);}')
                joint.run(self.src,self.dest,update=lambda _:None)
                self.assertTrue(math.isclose(verify_mesh(self.dest),volume))

    def test_empty_preserves_output(self):
        self.src.write_text('intersection(){cube(1);translate([4,0,0])cube(1);}')
        with patch.object(joint.render,'render',self.phone),self.assertRaises(RuntimeError):
            joint.run(self.src,self.dest,update=lambda _:None)
        self.assertEqual(self.dest.read_bytes(),b'old')

    def test_parallel_and_cancel(self):
        self.src.write_text('cube(2);translate([1,0,0])cube(2);')
        both=threading.Barrier(2,timeout=4)
        local=joint.local
        def laptop(src,dest,stop,strict=True):
            if dest.suffix=='.csg':
                return local(src,dest,stop,strict)
            both.wait()
            stop.wait(3)
            joint.check(stop)
        def mobile(src,dest,stop,update,root):
            both.wait()
            stop.set()
            joint.check(stop)
        with patch.object(joint,'local',laptop),patch.object(joint.render,'render',mobile):
            with self.assertRaises(InterruptedError):
                joint.run(self.src,self.dest,update=lambda _:None)
        self.assertEqual(self.dest.read_bytes(),b'old')
        self.assertFalse(list(self.dest.parent.glob('.pallas-*')))
