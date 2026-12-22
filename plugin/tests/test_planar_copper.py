"""Geometry, copper conversion, and electrical regression tests."""
import math
import unittest
from types import SimpleNamespace
from spiral_generator.models import (SpiralConfig, SpiralShape, TraceWidthMode,
    InterconnectMode, LayerWindingSpec, CopperLayerInfo)
from spiral_generator.geometry import generate_spiral_winding, solve_radial_width_profile
from spiral_generator.kicad_adapter import read_copper_thickness_um

class PlanarCopperTests(unittest.TestCase):
    def test_progression_and_fractional_clearance(self):
        for turns in (0.75,1,2.33,4,5.5,8):
            with self.subTest(turns=turns):
                p=solve_radial_width_profile(turns,6,32,.2,TraceWidthMode.PLANAR_MAGNETICS,.25,.15)
                self.assertAlmostEqual(p.radii[0]-p.widths[0]/2,3,places=8)
                self.assertAlmostEqual(p.radii[-1]+p.widths[-1]/2,16,places=8)
                self.assertGreaterEqual(min(p.widths),.15)
                self.assertGreater(p.widths[-1],p.widths[0])
                self.assertTrue(all(a<=b for a,b in zip(p.widths,p.widths[1:])))
                for t in p.ts:
                    if t>=1:
                        r,w=p.sample(t);r0,w0=p.sample(t-1)
                        self.assertAlmostEqual(r-r0-(w+w0)/2,.2,places=4)
    def test_manual_weight_scales_dcr_and_ampacity(self):
        c=SpiralConfig([LayerWindingSpec(3,'F.Cu',4)], width_mode=TraceWidthMode.PLANAR_MAGNETICS,inner_diameter_mm=6,outer_diameter_mm=22,auto_copper_thickness=False)
        m1=generate_spiral_winding(c).metrics
        c.copper_weight_oz=2
        m2=generate_spiral_winding(c).metrics
        self.assertAlmostEqual(m2.estimated_dcr_ohm,m1.estimated_dcr_ohm/2)
        self.assertAlmostEqual(m2.estimated_ampacity_a/m1.estimated_ampacity_a,2**.725)
        self.assertEqual(m2.layer_electrical[0][1:3],(70,'Manual'))
    def test_stackup_fallback_and_override(self):
        layers=[CopperLayerInfo(3,'F.Cu','F.Cu'),CopperLayerInfo(4,'In1.Cu','In1.Cu'),CopperLayerInfo(34,'B.Cu','B.Cu')]
        entries=[SimpleNamespace(layer=i,thickness=t) for i,t in [(3,70000),(4,17500),(34,0),(0,500000)]]
        board=SimpleNamespace(get_stackup=lambda:SimpleNamespace(layers=entries))
        detected=read_copper_thickness_um(board,layers)
        self.assertEqual(detected,{3:70,4:17.5})
        c=SpiralConfig([LayerWindingSpec(l.layer_id,l.canonical_name,3) for l in layers],stackup_thickness_um=detected,copper_weight_oz=1.5,interconnect=InterconnectMode.INDEPENDENT)
        m=generate_spiral_winding(c).metrics
        self.assertEqual([e[1:3] for e in m.layer_electrical],[(70,'Stackup'),(17.5,'Stackup'),(52.5,'Fallback')])
        self.assertTrue(any('fallback' in w.lower() for w in m.warnings))
        c.auto_copper_thickness=False
        m=generate_spiral_winding(c).metrics
        self.assertTrue(all(e[1:3]==(52.5,'Manual') for e in m.layer_electrical))
    def test_parallel_current_sharing(self):
        c=SpiralConfig([LayerWindingSpec(3,'F.Cu',3),LayerWindingSpec(34,'B.Cu',3)],stackup_thickness_um={3:35,34:70},interconnect=InterconnectMode.PARALLEL)
        m=generate_spiral_winding(c).metrics
        e=m.layer_electrical
        conductance=sum(1/x[3] for x in e)
        self.assertAlmostEqual(m.estimated_dcr_ohm,1/conductance)
        self.assertAlmostEqual(m.estimated_ampacity_a,min(x[3]*x[4] for x in e)*conductance)
    def test_unavailable_stackup(self):
        self.assertEqual(read_copper_thickness_um(object(),[CopperLayerInfo(3,'F.Cu','F.Cu')]),{})
    def test_invalid_manual_weight(self):
        c=SpiralConfig([LayerWindingSpec(3,'F.Cu',3)],copper_weight_oz=0)
        with self.assertRaises(ValueError):generate_spiral_winding(c)
