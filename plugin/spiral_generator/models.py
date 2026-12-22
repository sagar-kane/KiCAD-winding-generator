"""Data models for multi-layer PCB spiral winding generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Sequence


class SpiralShape(str, Enum):
    """Supported planar spiral geometries."""

    CIRCULAR = "circular"
    OCTAGONAL = "octagonal"
    SQUARE = "square"

    @property
    def label(self) -> str:
        return {
            SpiralShape.CIRCULAR: "Circular (Archimedean)",
            SpiralShape.OCTAGONAL: "Octagonal",
            SpiralShape.SQUARE: "Square / Rectangular",
        }[self]


class TraceWidthMode(str, Enum):
    """How copper trace width behaves from inner diameter (ID) to outer diameter (OD)."""

    CONSTANT = "constant"
    VARIABLE_OPTIMAL_DCR = "variable_optimal_dcr"
    VARIABLE_LINEAR = "variable_linear"
    PLANAR_MAGNETICS = "planar_magnetics"

    @property
    def label(self) -> str:
        return {
            TraceWidthMode.CONSTANT: "Constant Width",
            TraceWidthMode.VARIABLE_OPTIMAL_DCR: "Variable (ID -> OD, Original DCR Taper)",
            TraceWidthMode.PLANAR_MAGNETICS: "Planar Magnetics (geometric taper)",
            TraceWidthMode.VARIABLE_LINEAR: "Variable (ID -> OD, Linear / Equal-R per Turn)",
        }[self]

    @property
    def is_variable(self) -> bool:
        return self != TraceWidthMode.CONSTANT


class InterconnectMode(str, Enum):
    """How multiple copper layers are electrically interconnected."""

    SERIES = "series"
    PARALLEL = "parallel"
    INDEPENDENT = "independent"

    @property
    def label(self) -> str:
        return {
            InterconnectMode.SERIES: "Series (additive flux, alternating vias)",
            InterconnectMode.PARALLEL: "Parallel (shared inner & outer vias)",
            InterconnectMode.INDEPENDENT: "Independent (no inter-layer vias)",
        }[self]


class WindingDirection(str, Enum):
    """Rotational direction of current/winding viewed from top (F.Cu)."""

    CW = "cw"
    CCW = "ccw"

    @property
    def label(self) -> str:
        return {
            WindingDirection.CW: "Clockwise (CW)",
            WindingDirection.CCW: "Counter-Clockwise (CCW)",
        }[self]


class CopperOutputMode(str, Enum):
    """Representation of the generated copper in PCB Editor."""

    ZONES = "zones"
    TRACKS = "tracks"

    @property
    def label(self) -> str:
        return {self.ZONES: "Copper zones", self.TRACKS: "Copper tracks"}[self]


class ViaSpanMode(str, Enum):
    """Via drill span style for multi-layer stitching."""

    THROUGH = "through"
    BLIND_BURIED = "blind_buried"

    @property
    def label(self) -> str:
        return {
            ViaSpanMode.THROUGH: "Through-Hole (all layers, auto-staggered)",
            ViaSpanMode.BLIND_BURIED: "Blind / Buried (adjacent layer pair)",
        }[self]


@dataclass(frozen=True)
class CopperLayerInfo:
    """Metadata for a copper layer read from the active KiCad PCB."""

    layer_id: int
    canonical_name: str
    display_name: str

    @property
    def label(self) -> str:
        if self.display_name and self.display_name != self.canonical_name:
            return f"{self.canonical_name} ({self.display_name})"
        return self.canonical_name


@dataclass
class LayerWindingSpec:
    """Turn specification for a single copper layer."""

    layer_id: int
    layer_name: str
    turns: float


@dataclass
class SpiralConfig:
    """Complete configuration for generating a multi-layer PCB spiral winding."""

    layers: list[LayerWindingSpec]
    shape: SpiralShape = SpiralShape.CIRCULAR
    width_mode: TraceWidthMode = TraceWidthMode.CONSTANT
    interconnect: InterconnectMode = InterconnectMode.SERIES
    direction: WindingDirection = WindingDirection.CW
    via_span: ViaSpanMode = ViaSpanMode.THROUGH

    # Geometry (all dimensions in millimeters)
    inner_diameter_mm: float = 4.0
    outer_diameter_mm: float = 20.0  # Used when width_mode is variable (ID -> OD)
    trace_width_mm: float = 0.25  # Fixed width in CONSTANT mode
    min_trace_width_mm: float = 0.15  # Minimum fab floor in variable width modes
    trace_spacing_mm: float = 0.25
    aspect_ratio: float = 1.0  # Y/X ratio (1.0 = square/circle/regular octagon)
    start_angle_deg: float = 0.0
    segments_per_turn: int = 36  # Used for circular approximation

    # Via dimensions (mm)
    via_diameter_mm: float = 0.6
    via_drill_mm: float = 0.3

    # Placement & board metadata
    center_x_mm: float = 100.0
    center_y_mm: float = 100.0
    net_name: str = ""
    group_items: bool = True
    interactive_move: bool = False
    output_mode: CopperOutputMode = CopperOutputMode.ZONES

    repository_outline: bool = False  # native UI enables this by default
    auto_copper_thickness: bool = True
    copper_weight_oz: float = 1.0
    stackup_thickness_um: dict[int, float] = field(default_factory=dict)

    def copper_for_layer(self, layer_id: int) -> tuple[float, str]:
        """Return thickness in micrometers and the measurement source."""
        t = self.stackup_thickness_um.get(layer_id, 0.0)
        if self.auto_copper_thickness and math.isfinite(t) and t > 0:
            return t, "Stackup"
        return 35.0 * self.copper_weight_oz, "Fallback" if self.auto_copper_thickness else "Manual"

    @property
    def pitch_mm(self) -> float:
        """Center-to-center pitch between adjacent turns (constant-width mode)."""
        return self.trace_width_mm + self.trace_spacing_mm

    @property
    def total_turns(self) -> float:
        """Sum of turns across all configured layers."""
        return sum(layer.turns for layer in self.layers)

    @property
    def layer_count(self) -> int:
        return len(self.layers)


@dataclass(frozen=True)
class Point2D:
    """2D point in millimeters (KiCad PCB coordinate system: +X right, +Y down)."""

    x: float
    y: float


@dataclass(frozen=True)
class TrackSegment:
    """A straight copper track segment on a specific layer."""

    start: Point2D
    end: Point2D
    width_mm: float
    layer_id: int
    layer_name: str


@dataclass(frozen=True)
class ViaPlacement:
    """A stitching via connecting two or more copper layers."""

    position: Point2D
    diameter_mm: float
    drill_mm: float
    start_layer_id: int
    end_layer_id: int
    is_through: bool = True
    label: str = ""


@dataclass
class WindingMetrics:
    """Calculated geometric and electrical estimates for a generated winding."""

    layer_count: int
    total_turns: float
    turns_per_layer: list[tuple[str, float]]
    inner_diameter_mm: float
    outer_diameter_x_mm: float
    outer_diameter_y_mm: float
    min_trace_width_mm: float
    max_trace_width_mm: float
    total_copper_length_mm: float
    segment_count: int
    via_count: int
    estimated_inductance_uh: float
    estimated_dcr_ohm: float  # Copper trace resistance at 20 C
    estimated_ampacity_a: float  # IPC-2221 approximation, 20 C rise
    dcr_reduction_pct: float = 0.0  # Savings vs. constant-width spiral in same ID-OD window
    warnings: list[str] = field(default_factory=list)
    layer_electrical: list[tuple[str, float, str, float, float]] = field(default_factory=list)


@dataclass
class WindingGeometry:
    """Complete generated geometry ready for preview or KiCad IPC creation."""

    tracks: list[TrackSegment]
    vias: list[ViaPlacement]
    terminal_start: Point2D | None
    terminal_end: Point2D | None
    metrics: WindingMetrics

    zone_outlines: dict = field(default_factory=dict)
    layer_terminals: dict = field(default_factory=dict)

    def tracks_for_layer(self, layer_id: int) -> Sequence[TrackSegment]:
        return [t for t in self.tracks if t.layer_id == layer_id]
