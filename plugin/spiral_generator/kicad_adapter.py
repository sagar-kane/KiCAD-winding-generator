"""KiCad 10.99+ IPC API (`kipy`) adapter for reading board layers and committing spiral windings.

Follows KiCad's modern out-of-process IPC API architecture (replacing the removed
SWIG `pcbnew` bindings in KiCad 10.99 / 11.0).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

from .models import (
    CopperLayerInfo,
    CopperOutputMode,
    SpiralConfig,
    WindingGeometry,
)

logger = logging.getLogger(__name__)


class KiCadConnectionError(RuntimeError):
    """Raised when the plugin cannot connect to KiCad's IPC API or open board."""


@dataclass
class BoardContext:
    """Snapshot of the active KiCad PCB needed to populate the plugin UI."""

    board_name: str
    kicad_version: str
    copper_layer_count: int
    enabled_copper_layers: list[CopperLayerInfo]
    visible_copper_layers: list[CopperLayerInfo]
    active_layer_id: int
    net_names: list[str]
    default_center_x_mm: float = 100.0
    default_center_y_mm: float = 100.0
    is_demo: bool = False
    stackup_thickness_um: dict[int, float] = field(default_factory=dict)
    _board: Any = field(default=None, repr=False)
    _kicad: Any = field(default=None, repr=False)

    @property
    def is_connected(self) -> bool:
        return self._board is not None and not self.is_demo


def create_demo_context(layer_count: int = 4) -> BoardContext:
    """Create a standalone demo BoardContext for offline preview/testing."""
    # Standard KiCad BoardLayer enum IDs: BL_F_Cu=3, BL_In1_Cu=4, ..., BL_B_Cu=34
    layers: list[CopperLayerInfo] = [
        CopperLayerInfo(layer_id=3, canonical_name="F.Cu", display_name="F.Cu")
    ]
    for idx in range(1, max(1, layer_count - 1)):
        name = f"In{idx}.Cu"
        layers.append(
            CopperLayerInfo(
                layer_id=3 + idx, canonical_name=name, display_name=name
            )
        )
    if layer_count >= 2:
        layers.append(
            CopperLayerInfo(layer_id=34, canonical_name="B.Cu", display_name="B.Cu")
        )

    return BoardContext(
        board_name="Demo Board (Offline Preview)",
        kicad_version="Demo Mode",
        copper_layer_count=len(layers),
        enabled_copper_layers=layers,
        visible_copper_layers=list(layers),
        active_layer_id=layers[0].layer_id,
        net_names=["", "COIL_1", "COIL_2", "GND", "VCC"],
        default_center_x_mm=100.0,
        default_center_y_mm=100.0,
        is_demo=True,
    )


def _extract_copper_layers(board: Any) -> tuple[int, list[CopperLayerInfo], list[CopperLayerInfo]]:
    """Read enabled copper layers and currently visible copper layers from KiCad."""
    from kipy.util.board_layer import canonical_name, is_copper_layer

    copper_count = int(board.get_copper_layer_count())
    enabled_ids = [
        int(layer_id)
        for layer_id in board.get_enabled_layers()
        if is_copper_layer(layer_id)
    ]
    # KiCad BoardLayer IDs are ordered physically top-to-bottom:
    # BL_F_Cu (3) < BL_In1_Cu (4) < ... < BL_In30_Cu (33) < BL_B_Cu (34)
    enabled_ids.sort()

    def build_info(layer_id: int) -> CopperLayerInfo:
        canon = canonical_name(layer_id)
        try:
            display = board.get_layer_name(layer_id) or canon
        except Exception:
            display = canon
        return CopperLayerInfo(
            layer_id=layer_id,
            canonical_name=canon,
            display_name=display,
        )

    enabled_infos = [build_info(lid) for lid in enabled_ids]
    enabled_map = {info.layer_id: info for info in enabled_infos}

    visible_infos: list[CopperLayerInfo] = []
    try:
        visible_ids = [
            int(layer_id)
            for layer_id in board.get_visible_layers()
            if is_copper_layer(layer_id) and int(layer_id) in enabled_map
        ]
        visible_ids.sort()
        visible_infos = [enabled_map[lid] for lid in visible_ids]
    except Exception as exc:
        logger.debug("Could not read visible layers: %s", exc)
        visible_infos = list(enabled_infos)

    if not visible_infos:
        visible_infos = list(enabled_infos)

    return copper_count, enabled_infos, visible_infos


def read_copper_thickness_um(board: Any, layers: list[CopperLayerInfo]) -> dict[int, float]:
    """Read physical copper stackup using the IPC wrapper (nanometers -> um)."""
    allowed = {l.layer_id for l in layers}
    result = {}
    try:
        for entry in board.get_stackup().layers:
            lid = int(entry.layer)
            if lid in allowed:
                thickness = float(entry.thickness) / 1000.0
                if math.isfinite(thickness) and thickness > 0:
                    result[lid] = thickness
    except Exception as exc:
        logger.warning("Could not read physical stackup: %s", exc)
    return result


def _infer_default_center_mm(board: Any) -> tuple[float, float]:
    """Infer a sensible placement center from Edge.Cuts bounding box or grid origin."""
    from kipy.proto.board import board_commands_pb2, board_types_pb2
    from kipy.util.units import to_mm

    try:
        edge_shapes = [
            shape
            for shape in board.get_shapes()
            if getattr(shape, "layer", None) == board_types_pb2.BoardLayer.BL_Edge_Cuts
        ]
        if edge_shapes:
            bboxes = board.get_item_bounding_box(edge_shapes)
            valid = [box for box in bboxes if box is not None]
            if valid:
                min_x = min(box.pos.x for box in valid)
                min_y = min(box.pos.y for box in valid)
                max_x = max(box.pos.x + box.size.x for box in valid)
                max_y = max(box.pos.y + box.size.y for box in valid)
                return round(to_mm((min_x + max_x) / 2.0), 3), round(
                    to_mm((min_y + max_y) / 2.0), 3
                )
    except Exception as exc:
        logger.debug("Could not compute Edge.Cuts center: %s", exc)

    try:
        origin = board.get_origin(board_commands_pb2.BoardOriginType.BOT_GRID)
        if origin is not None:
            return round(to_mm(origin.x), 3), round(to_mm(origin.y), 3)
    except Exception as exc:
        logger.debug("Could not read grid origin: %s", exc)

    return 100.0, 100.0


def connect_to_kicad(
    socket_path: str | None = None,
    kicad_token: str | None = None,
    timeout_ms: int = 20000,
) -> BoardContext:
    """Connect to the active KiCad PCB Editor via the IPC API and read board metadata."""
    try:
        import kipy
    except ImportError as exc:
        raise KiCadConnectionError(
            "The 'kicad-python' (kipy) library is not installed in this Python environment.\n"
            "Install it with: pip install kicad-python"
        ) from exc

    try:
        kicad = kipy.KiCad(
            socket_path=socket_path,
            kicad_token=kicad_token,
            timeout_ms=timeout_ms,
        )
        kicad.ping()
    except Exception as exc:
        raise KiCadConnectionError(
            "Could not connect to the KiCad IPC API server.\n\n"
            "Please verify:\n"
            "1. KiCad 10.99 (or 10.0+) is running with a PCB open in the PCB Editor.\n"
            "2. Preferences -> Plugins -> 'Enable KiCad API' is checked.\n\n"
            f"Details: {exc}"
        ) from exc

    try:
        version_str = str(kicad.get_version())
    except Exception:
        version_str = "KiCad IPC"

    try:
        board = kicad.get_board()
    except Exception as exc:
        raise KiCadConnectionError(
            "Connected to KiCad, but no open PCB document was found.\n"
            "Please open a .kicad_pcb file in the PCB Editor and try again.\n\n"
            f"Details: {exc}"
        ) from exc

    copper_count, enabled_layers, visible_layers = _extract_copper_layers(board)
    if not enabled_layers:
        raise KiCadConnectionError(
            "The open board reports no enabled copper layers."
        )

    try:
        active_layer_id = int(board.get_active_layer())
    except Exception:
        active_layer_id = enabled_layers[0].layer_id

    net_names = [""]
    try:
        nets = board.get_nets()
        seen: set[str] = {""}
        for net in nets:
            name = (net.name or "").strip()
            if name and name not in seen:
                seen.add(name)
                net_names.append(name)
        net_names = [""] + sorted(net_names[1:])
    except Exception as exc:
        logger.debug("Could not read board nets: %s", exc)

    cx, cy = _infer_default_center_mm(board)

    return BoardContext(
        board_name=getattr(board, "name", "Active PCB"),
        kicad_version=version_str,
        copper_layer_count=copper_count,
        enabled_copper_layers=enabled_layers,
        visible_copper_layers=visible_layers,
        active_layer_id=active_layer_id,
        net_names=net_names,
        default_center_x_mm=cx,
        default_center_y_mm=cy,
        is_demo=False,
        stackup_thickness_um=read_copper_thickness_um(board, enabled_layers),
        _board=board,
        _kicad=kicad,
    )


def commit_winding_to_board(context, config, geometry, *, refill=False, polygons=None):
    """Create copper zones or tracks, native vias and a non-copper center graphic atomically."""
    if not context.is_connected:
        raise KiCadConnectionError("Not connected to a live KiCad board.")
    from kipy.board_types import Group, Via, Zone, Track, BoardCircle, BoardLayer
    from kipy.geometry import Vector2, PolyLine, PolyLineNode, PolygonWithHoles
    from kipy.proto.board.board_types_pb2 import (ViaType, IslandRemovalMode,
        ZoneFillMode, ZoneConnectionStyle)
    from kipy.proto.common.types.enums_pb2 import StrokeLineStyle
    from kipy.util.units import from_mm
    from .zone_export import zone_polygons

    board = context._board
    selected_net = None
    if config.net_name:
        selected_net = next((n for n in board.get_nets() if n.name == config.net_name), None)
        if selected_net is None:
            raise KiCadConnectionError(f"Net {config.net_name!r} no longer exists; refresh the board.")
    mode = CopperOutputMode(config.output_mode)
    if geometry.zone_outlines and mode != CopperOutputMode.ZONES:
        raise ValueError("GitHub arc outlines require copper zone output.")
    if len({l.layer_id for l in config.layers if l.turns > 0}) != sum(l.turns > 0 for l in config.layers):
        raise ValueError("Each active winding must occupy a distinct copper layer.")

    def ring(coords):
        line = PolyLine()
        for x, y in list(coords)[:-1]:
            line.append(PolyLineNode.from_xy(round(x * 1_000_000), round(y * 1_000_000)))
        line.closed = True
        return line

    items_to_create = []
    if mode == CopperOutputMode.ZONES:
        polygons = zone_polygons(geometry) if polygons is None else polygons
        for layer, parts in polygons.items():
            for index, part in enumerate(parts, 1):
                outline = PolygonWithHoles()
                outline.outline = ring(part.exterior.coords)
                for hole in part.interiors:
                    outline.add_hole(ring(hole.coords))
                zone = Zone()
                zone.name = f"Spiral winding {layer}-{index}"
                zone.layers = [layer]
                zone.outline = outline
                zone.clearance = from_mm(config.trace_spacing_mm)
                # Do not prune the isolated ends or narrow tapered inner winding.
                zone.min_thickness = from_mm(min(0.05, min((t.width_mm for t in geometry.tracks_for_layer(layer)), default=geometry.metrics.min_trace_width_mm) / 4))
                zone.island_mode = IslandRemovalMode.IRM_NEVER
                zone.connection.zone_connection = ZoneConnectionStyle.ZCS_FULL
                zone.proto.copper_settings.fill_mode = ZoneFillMode.ZFM_SOLID
                if selected_net is not None:
                    zone.net = selected_net
                items_to_create.append(zone)
    else:
        for spec in geometry.tracks:
            track = Track()
            track.start = Vector2.from_xy_mm(spec.start.x, spec.start.y)
            track.end = Vector2.from_xy_mm(spec.end.x, spec.end.y)
            track.layer = spec.layer_id
            track.width = from_mm(spec.width_mm)
            if selected_net is not None:
                track.net = selected_net
            items_to_create.append(track)
    zone_count = len(items_to_create) if mode == CopperOutputMode.ZONES else 0
    track_count = len(items_to_create) if mode == CopperOutputMode.TRACKS else 0
    for spec in geometry.vias:
        via = Via()
        via.position = Vector2.from_xy_mm(spec.position.x, spec.position.y)
        via.type = ViaType.VT_THROUGH if spec.is_through else ViaType.VT_BLIND_BURIED
        if not spec.is_through:
            via.padstack.drill.start_layer = spec.start_layer_id
            via.padstack.drill.end_layer = spec.end_layer_id
        via.diameter = from_mm(spec.diameter_mm)
        via.drill_diameter = from_mm(spec.drill_mm)
        if selected_net is not None:
            via.net = selected_net
        items_to_create.append(via)

    # A native graphic circle has a center snap point in KiCad's graphic tools.
    # Dwgs.User has no copper, drill, mask or paste output.
    marker = BoardCircle()
    marker.layer = BoardLayer.BL_Dwgs_User
    marker.center = Vector2.from_xy_mm(config.center_x_mm, config.center_y_mm)
    radius = min(0.5, config.inner_diameter_mm * min(1, config.aspect_ratio) / 8)
    marker.radius_point = Vector2.from_xy_mm(config.center_x_mm + radius, config.center_y_mm)
    marker.attributes.stroke.width = from_mm(min(0.1, radius / 4))
    marker.attributes.fill.filled = False
    marker.attributes.stroke.style = StrokeLineStyle.SLS_SOLID
    items_to_create.append(marker)

    commit = board.begin_commit()
    group_created = False
    group_item = None
    try:
        created = list(board.create_items(items_to_create))
        if len(created) != len(items_to_create):
            raise RuntimeError(f"KiCad created {len(created)} of {len(items_to_create)} items.")
        if config.group_items:
            group = Group()
            group.proto.name = f"SpiralWinding_{config.shape.value}_{config.total_turns:g}T_{config.layer_count}L"
            group.items = created
            groups = list(board.create_items(group))
            if len(groups) != 1:
                raise RuntimeError("Could not create winding group.")
            group_item = groups[0]
            group_created = True
        board.push_commit(commit, message=f"Generate {config.shape.value} spiral winding {mode.value}")
    except Exception:
        try:
            board.drop_commit(commit)
        except Exception:
            logger.exception("Could not roll back commit")
        raise

    # Failures here must not misreport a successful board commit as a failure.
    notices = []
    selection = [group_item] if group_item is not None else created
    try:
        board.clear_selection()
        board.add_to_selection(selection)
    except Exception as exc:
        notices.append(f"Could not select generated items: {exc}")
    move_started = False
    if config.interactive_move:
        try:
            board.interactive_move([item.id for item in selection])
            move_started = True
        except Exception as exc:
            notices.append(f"Could not start interactive move: {exc}")
    if mode == CopperOutputMode.ZONES:
        if refill and not config.interactive_move:
            try:
                board.refill_zones(block=False)
                notices.append("Board zone refill requested.")
            except Exception as exc:
                notices.append(f"Zone refill failed: {exc}. Press B in PCB Editor.")
        else:
            notices.append("Press B in PCB Editor after final placement to fill zones.")
    else:
        notices.append("Native tracks created; no zone refill required for the winding.")
    return {"zones": zone_count, "vias": len(geometry.vias), "center_markers": 1,
            "tracks": track_count, "created_items": len(created), "grouped": int(group_created),
            "move_started": move_started, "notices": notices}
