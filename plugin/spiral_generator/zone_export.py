"""Convert Gemini's variable-width segment geometry into copper zone outlines.

Union the exact rounded segment envelopes; no convex hull or turn-gap filling.
All coordinates are in mm until serialized by the adapter.
"""
from collections import defaultdict
from shapely.geometry import LineString
from shapely.ops import unary_union
from shapely.geometry.polygon import orient
from shapely import set_precision


def zone_polygons(geometry):
    if geometry.zone_outlines:
        return geometry.zone_outlines
    by_layer = defaultdict(list)
    for seg in geometry.tracks:
        if seg.width_mm <= 0:
            raise ValueError('Invalid copper width')
        # Circular caps reproduce the original native track footprint.
        line = LineString([(seg.start.x, seg.start.y), (seg.end.x, seg.end.y)])
        by_layer[seg.layer_id].append(line.buffer(seg.width_mm / 2, quad_segs=12))
    result = {}
    for layer, parts in by_layer.items():
        # Match KiCad's one-nanometer coordinate resolution.
        copper = set_precision(unary_union(parts), 0.000001)
        if copper.is_empty or not copper.is_valid or copper.geom_type not in ('Polygon', 'MultiPolygon'):
            raise ValueError(f'Invalid zone polygon on copper layer {layer}')
        polygons = [copper] if copper.geom_type == 'Polygon' else list(copper.geoms)
        result[layer] = [orient(p, sign=1.0) for p in polygons]
    return result


def topology_warnings(polygons):
    warnings = []
    for layer, parts in polygons.items():
        if len(parts) > 1:
            warnings.append(f'Layer {layer}: {len(parts)} disconnected copper outlines; check continuity.')
        if any(p.interiors for p in parts):
            warnings.append(f'Layer {layer}: closed copper loops detected in source geometry; check for turn shortcuts.')
    return warnings
