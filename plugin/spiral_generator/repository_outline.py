"""Circular annular spiral outline following python-planar-magnetics Spiral.

Arc equations and straight connections from Donny Zimmanck's
planar_magnetics/windings/spirals.py, Apache-2.0 (see THIRD_PARTY_NOTICES.md).
Adapted to millimeter PCB coordinates and sampled zone outlines. No smoothing
(radius=0 in upstream). This is not a swept centerline or buffered track.
"""
from __future__ import annotations
import math
from shapely.geometry import Polygon, Point
from shapely.geometry.polygon import orient
from .models import (SpiralShape, TraceWidthMode, InterconnectMode, CopperOutputMode,
                     WindingDirection, WindingMetrics, WindingGeometry, Point2D)

# Chord sagitta at most 1 um, reduced further on small clearances.
MAX_SAGITTA_MM = .001


def arc_boundaries(inner_radius, outer_radius, turns, spacing):
    """Return upstream arc triples (radius, start angle, end angle), in order."""
    if not isinstance(turns, int) or turns < 1:
        raise ValueError('GitHub outline requires positive whole turns per active layer.')
    if not 0 < spacing < inner_radius < outer_radius:
        raise ValueError('GitHub outline requires 0 < spacing < inner radius < outer radius.')
    radii = [(inner_radius ** (1-i/turns)) * (outer_radius ** (i/turns))
             for i in range(turns)]
    outer = [r-spacing for r in radii[1:]] + [outer_radius]
    if any(b <= a for a,b in zip(radii,outer)):
        raise ValueError('Not enough radial space for the requested turns and clearance.')
    arcs = [(radii[0], -math.pi+math.acos(1-spacing/radii[0]), math.pi)]
    for r0,r1 in zip(radii[:-1],radii[1:]):
        arcs.append((r1,-math.pi+math.acos(r0/r1),math.pi))
    last = radii[-1]
    arcs.append((outer_radius,math.pi+math.acos(last/outer_radius),
                 -math.pi+math.acos((last-spacing)/outer_radius)))
    for r0,r1 in zip(radii[-2::-1],radii[-1:0:-1]):
        arcs.append((r1-spacing,math.pi,-math.pi+math.acos((r0-spacing)/(r1-spacing))))
    return arcs,radii,outer


def outline(config, turns):
    ri,ro=config.inner_diameter_mm/2,config.outer_diameter_mm/2
    if not math.isfinite(turns) or turns != int(turns):
        raise ValueError('GitHub outline requires whole turns. Uncheck GitHub outline for fractional turns.')
    arcs,inner,outer=arc_boundaries(ri,ro,int(turns),config.trace_spacing_mm)
    widths=[b-a for a,b in zip(inner,outer)]
    if min(widths) < config.min_trace_width_mm-1e-9:
        raise ValueError(f'GitHub outline minimum annular width {min(widths):.3f} mm is below requested {config.min_trace_width_mm:.3f} mm. Increase OD or reduce turns.')
    # The upstream Arc convention uses positive Y mathematically; KiCad positive Y
    # is down, making the inner-to-outer traversal clockwise in the editor.
    sign=1 if config.direction==WindingDirection.CW else -1
    rot=math.radians(config.start_angle_deg); c,s=math.cos(rot),math.sin(rot)
    def transform(r,a):
        x,y=r*math.cos(a),sign*r*math.sin(a)
        return (config.center_x_mm+x*c-y*s,config.center_y_mm+x*s+y*c)
    sagitta=min(MAX_SAGITTA_MM,config.trace_spacing_mm/100,min(widths)/100)
    pts=[]; ends=[]
    for r,a,b in arcs:
        step=2*math.acos(max(-1,min(1,1-sagitta/r)))
        n=max(1,math.ceil(abs(b-a)/min(step,math.pi/18)))
        if n+len(pts)>100000:raise ValueError('GitHub outline exceeds 100,000 vertices.')
        segment=[transform(r,a+(b-a)*i/n) for i in range(n+1)]
        pts.extend(segment); ends.append((segment[0],segment[-1]))
    poly=orient(Polygon(pts),sign=1)
    if not poly.is_valid or poly.is_empty or poly.interiors:
        raise ValueError('GitHub outline self-intersects or forms a closed copper loop for these dimensions.')
    # The flat outer end joins the last inner arc to the first outer arc;
    # the flat inner end joins the last outer arc to the first inner arc.
    def mid(a,b):return Point2D((a[0]+b[0])/2,(a[1]+b[1])/2)
    start=mid(ends[-1][1],ends[0][0]); end=mid(ends[int(turns)-1][1],ends[int(turns)][0])
    return poly,start,end,inner,outer,widths


def generate_repository_winding(config):
    from .geometry import validate_config, _estimate_inductance_uh, _COPPER_RESISTIVITY_OHM_M
    if (config.shape!=SpiralShape.CIRCULAR or not math.isclose(config.aspect_ratio,1) or
            config.width_mode!=TraceWidthMode.PLANAR_MAGNETICS or
            config.output_mode!=CopperOutputMode.ZONES or
            config.interconnect!=InterconnectMode.INDEPENDENT):
        raise ValueError('GitHub outline uses circular geometric-taper zones with independent open terminals. Uncheck GitHub outline for legacy shapes, tracks or via stitching.')
    warnings=validate_config(config)
    active=[l for l in config.layers if l.turns>0]
    if len({l.layer_id for l in active})!=len(active):raise ValueError('Duplicate active copper layers.')
    polygons={}; electrical=[]; terminals={}; widths=[]; lengths=0; baseline=0
    for layer in active:
        poly,start,end,inner,outer,ws=outline(config,layer.turns)
        polygons[layer.layer_id]=[poly]; terminals[layer.layer_id]=(start,end); widths.extend(ws)
        thickness,source=config.copper_for_layer(layer.layer_id)
        # Upstream annulus DCR calculation, at 20 C, with thickness in meters.
        factor=2*math.pi*_COPPER_RESISTIVITY_OHM_M/(thickness*1e-6)
        resistance=sum(factor/math.log(b/a) for a,b in zip(inner,outer))
        lengths+=sum(math.pi*(a+b) for a,b in zip(inner,outer))
        capacity=(.048 if layer.layer_name in ('F.Cu','B.Cu') else .024)*20**.44*((min(ws)/.0254)*(thickness/25.4))**.725
        electrical.append((layer.layer_name,thickness,source,resistance,capacity))
        n=int(layer.turns); gap=config.trace_spacing_mm; ri=config.inner_diameter_mm/2; ro=config.outer_diameter_mm/2
        w=(ro-ri-(n-1)*gap)/n
        baseline+=sum(factor/math.log((ri+i*(w+gap)+w)/(ri+i*(w+gap))) for i in range(n))
    dcr=sum(e[3] for e in electrical)
    if any(e[2]=='Fallback' for e in electrical):warnings.append('Missing physical copper thickness: manual fallback used on listed layers.')
    warnings.append('Open terminals on every layer; no vias or inter-layer connections. DCR sum and minimum ampacity are summaries, not a connected rating. Annular estimates exclude transition current crowding and thermal coupling.')
    bounds=[p.bounds for parts in polygons.values() for p in parts]
    ox=max(b[2] for b in bounds)-min(b[0] for b in bounds); oy=max(b[3] for b in bounds)-min(b[1] for b in bounds)
    m=WindingMetrics(layer_count=len(active),total_turns=sum(l.turns for l in active),turns_per_layer=[(l.layer_name,l.turns) for l in active],inner_diameter_mm=config.inner_diameter_mm,outer_diameter_x_mm=ox,outer_diameter_y_mm=oy,min_trace_width_mm=min(widths),max_trace_width_mm=max(widths),total_copper_length_mm=lengths,segment_count=sum(len(p.exterior.coords)-1 for parts in polygons.values() for p in parts),via_count=0,estimated_inductance_uh=_estimate_inductance_uh(config,active,(ox+oy)/2),estimated_dcr_ohm=dcr,estimated_ampacity_a=min(e[4] for e in electrical),dcr_reduction_pct=100*(baseline-dcr)/baseline,warnings=warnings,layer_electrical=electrical)
    return WindingGeometry([],[],terminals[active[0].layer_id][0],terminals[active[-1].layer_id][1],m,zone_outlines=polygons,layer_terminals=terminals)
