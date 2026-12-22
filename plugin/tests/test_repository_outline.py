"""Regression tests for the upstream arc-boundary zone mode."""
import math
import sys
import types
import unittest
from pathlib import Path
from shapely.geometry import Point, Polygon
from spiral_generator.models import (SpiralConfig, SpiralShape, TraceWidthMode,
    InterconnectMode, WindingDirection, CopperOutputMode, LayerWindingSpec)
from spiral_generator.geometry import generate_spiral_winding
from spiral_generator.repository_outline import arc_boundaries
from spiral_generator.zone_export import zone_polygons, topology_warnings
from spiral_generator.kicad_adapter import create_demo_context, commit_winding_to_board


def cfg(**kwargs):
    defaults=dict(layers=[LayerWindingSpec(3,'F.Cu',4),LayerWindingSpec(34,'B.Cu',3)],
                  width_mode=TraceWidthMode.PLANAR_MAGNETICS,repository_outline=True,
                  interconnect=InterconnectMode.INDEPENDENT,inner_diameter_mm=6,
                  outer_diameter_mm=22,center_x_mm=0,center_y_mm=0)
    defaults.update(kwargs)
    return SpiralConfig(**defaults)


class RepositoryOutlineTests(unittest.TestCase):
    def test_source_arc_equations_and_straight_transitions(self):
        # Independent literal upstream formula evaluation; compare each arc and
        # the implicit connecting straight edges, not just nominal ID and OD.
        for n in range(1,9):
            ri,ro,gap=3,11,.25
            r=[(ri**(n-i)*ro**i)**(1/n) for i in range(n)]
            reference=[(r[0],-math.pi+math.acos(1-gap/r[0]),math.pi)]
            for a,b in zip(r[:-1],r[1:]):
                reference.append((b,-math.pi+math.acos(gap/b+a*(1-gap/a)/b),math.pi))
            a0=math.acos(gap/ro+r[-1]*(1-gap/r[-1])/ro)
            a1=math.acos(r[-1]*(1-gap/r[-1])/ro)
            reference.append((ro,math.pi+a0,-math.pi+a1))
            for a,b in zip(r[-2::-1],r[-1:0:-1]):
                reference.append((b-gap,math.pi,-math.pi+math.acos((a-gap)/(b-gap))))
            actual,inner,outer=arc_boundaries(ri,ro,n,gap)
            for triples in zip(actual,reference):
                for a,b in zip(*triples):self.assertAlmostEqual(a,b,places=12)
            # The open-terminal cap edges are straight and parallel.
            for left,right in [(actual[-1],actual[0]),(actual[n-1],actual[n])]:
                self.assertAlmostEqual(left[0]*math.cos(left[2]),right[0]*math.cos(right[1]),places=12)
            c=cfg(layers=[LayerWindingSpec(3,'F.Cu',n)])
            g=generate_spiral_winding(c); p=zone_polygons(g)[3][0]
            coords=[]
            for radius,start,end in reference:
                coords.extend((radius*math.cos(start+(end-start)*i/2000),radius*math.sin(start+(end-start)*i/2000)) for i in range(2001))
            expected=Polygon(coords)
            self.assertLess(p.boundary.hausdorff_distance(expected.boundary),.0011)
            self.assertFalse(p.interiors);self.assertFalse(p.covers(Point(0,0)));self.assertTrue(p.is_valid)
            self.assertEqual(g.vias,[]);self.assertEqual(g.tracks,[])
            self.assertFalse(topology_warnings(zone_polygons(g)))
            for terminal in (g.terminal_start,g.terminal_end):
                self.assertLess(p.boundary.distance(Point(terminal.x,terminal.y)),1e-8)
    def test_layer_turn_counts_thickness_and_rotation(self):
        for direction in WindingDirection:
            for rotation in (0,45,90,180):
                c=cfg(direction=direction,start_angle_deg=rotation,center_x_mm=100,center_y_mm=100,
                      stackup_thickness_um={3:35,34:70})
                g=generate_spiral_winding(c); p=zone_polygons(g)
                self.assertEqual(set(p),{3,34});self.assertEqual(set(g.layer_terminals),{3,34})
                self.assertEqual(g.metrics.total_turns,7);self.assertEqual(g.metrics.via_count,0)
                self.assertEqual([e[1] for e in g.metrics.layer_electrical],[35,70])
                self.assertTrue(all(not parts[0].interiors for parts in p.values()))
        c=cfg(auto_copper_thickness=False,copper_weight_oz=1)
        a=generate_spiral_winding(c).metrics;c.copper_weight_oz=2;b=generate_spiral_winding(c).metrics
        self.assertAlmostEqual(a.estimated_dcr_ohm/2,b.estimated_dcr_ohm)
        self.assertAlmostEqual(b.estimated_ampacity_a/a.estimated_ampacity_a,2**.725)
    def test_reject_incompatible_modes_without_silent_fallback(self):
        for kwargs in (dict(output_mode=CopperOutputMode.TRACKS),dict(shape=SpiralShape.SQUARE),
                dict(interconnect=InterconnectMode.SERIES),dict(interconnect=InterconnectMode.PARALLEL),
                dict(aspect_ratio=1.2),dict(layers=[LayerWindingSpec(3,'F.Cu',2.5)]),
                dict(outer_diameter_mm=7),dict(min_trace_width_mm=4)):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):generate_spiral_winding(cfg(**kwargs))
    def test_native_zone_payload_no_vias(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'vendor'))
        for dep in ('pynng','zstandard'):
            try:__import__(dep)
            except ImportError:sys.modules[dep]=types.ModuleType(dep)
        from kipy.board_types import Zone, Via, Track, BoardCircle, Group, Net
        class Board:
            def __init__(self):self.items=[];self.ops=[]
            def get_nets(self):return [Net(name='COIL')]
            def begin_commit(self):return 'commit'
            def create_items(self,items):
                if not isinstance(items,list):items=[items]
                for item in items:
                    item.proto.id.value=f'id-{len(self.items)}';item.proto.SerializeToString();self.items.append(item)
                return items
            def push_commit(self,*a,**kw):self.ops.append('push')
            def drop_commit(self,*a):self.ops.append('drop')
            def clear_selection(self):pass
            def add_to_selection(self,*a):pass
            def refill_zones(self,**kw):self.ops.append('refill')
        c=cfg(net_name='COIL');g=generate_spiral_winding(c);ctx=create_demo_context();ctx.is_demo=False;ctx._board=Board()
        result=commit_winding_to_board(ctx,c,g,refill=True)
        self.assertEqual((result['zones'],result['vias'],result['tracks'],result['center_markers']),(2,0,0,1))
        self.assertEqual(sum(isinstance(i,Group) for i in ctx._board.items),1)
        self.assertEqual(sum(isinstance(i,BoardCircle) for i in ctx._board.items),1)
        self.assertFalse(any(isinstance(i,(Track,Via)) for i in ctx._board.items))
        for zone in (i for i in ctx._board.items if isinstance(i,Zone)):
            self.assertEqual(zone.net.name,'COIL');self.assertTrue(zone.outline.outline.closed)
            poly=g.zone_outlines[zone.layers[0]][0]
            coords=list(poly.exterior.coords)[:-1]
            self.assertEqual([(n.point.x,n.point.y) for n in zone.outline.outline],[(round(x*1e6),round(y*1e6)) for x,y in coords])
        self.assertEqual(ctx._board.ops,['push','refill'])
