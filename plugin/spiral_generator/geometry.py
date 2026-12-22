"""Pure-Python multi-layer PCB spiral winding geometry engine.

Generates DRC-aware tracks and stitching vias for Circular (Archimedean),
Octagonal, and Square/Rectangular planar windings across arbitrary copper
layer counts, supporting:
- Constant trace width OR variable trace width bounded by ID and OD
  (Lagrange-optimal w(r) ~ sqrt(r) to minimize DC resistance / maximize current
  capacity, or linear w(r) ~ r for equal resistance per turn),
- Uniform or custom per-layer turn counts (including fractional turns),
- Series (additive magnetic flux), Parallel, and Independent interconnections.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

from .models import (
    InterconnectMode,
    LayerWindingSpec,
    Point2D,
    SpiralConfig,
    SpiralShape,
    TraceWidthMode,
    TrackSegment,
    ViaPlacement,
    ViaSpanMode,
    WindingDirection,
    WindingGeometry,
    WindingMetrics,
)

# Copper resistivity at 20 C (ohm * m)
_COPPER_RESISTIVITY_OHM_M = 1.68e-8
_MU_0 = 4.0 * math.pi * 1e-7


class SpiralValidationError(ValueError):
    """Raised when spiral configuration parameters are physically invalid."""


@dataclass
class RadialWidthProfile:
    """Continuous centerline radius r(t) and copper width w(t) over turn t in [0, N].

    Guarantees exact copper-to-copper clearance `spacing` between every adjacent
    turn r(t+1) - r(t) - (w(t) + w(t+1))/2 == spacing (when N > 1), with inner
    copper edge at r_in and outer copper edge at r_out in variable-width modes.
    """

    turns: float
    ts: list[float]
    radii: list[float]
    widths: list[float]

    def sample(self, t: float) -> tuple[float, float]:
        """Linearly interpolate (centerline_radius_mm, trace_width_mm) at turn t."""
        if t <= 0.0:
            return self.radii[0], self.widths[0]
        if t >= self.turns:
            return self.radii[-1], self.widths[-1]
        idx = min(len(self.ts)-2, bisect_right(self.ts, t)-1)
        frac = (t-self.ts[idx])/(self.ts[idx+1]-self.ts[idx])
        r = self.radii[idx] + frac * (self.radii[idx + 1] - self.radii[idx])
        w = self.widths[idx] + frac * (self.widths[idx + 1] - self.widths[idx])
        return r, w

    @property
    def min_width(self) -> float:
        return min(self.widths)

    @property
    def max_width(self) -> float:
        return max(self.widths)

    @property
    def inner_radius(self) -> float:
        return self.radii[0]

    @property
    def outer_radius(self) -> float:
        return self.radii[-1]


def solve_radial_width_profile(
    turns: float,
    inner_diameter_mm: float,
    outer_diameter_mm: float,
    spacing_mm: float,
    width_mode: TraceWidthMode,
    constant_width_mm: float,
    min_width_mm: float,
) -> RadialWidthProfile:
    """Compute r(t) and w(t) for a layer's turns.

    - CONSTANT mode: constant width `constant_width_mm`, centerline starts at
      `inner_diameter_mm / 2` with uniform pitch `constant_width_mm + spacing_mm`.
    - VARIABLE_OPTIMAL_DCR: solves w(r) = max(min_width, lambda * sqrt(r)) to
      minimize total DC resistance while fitting strictly between ID and OD.
    - VARIABLE_LINEAR: solves w(r) = max(min_width, lambda * r) so trace width
      grows linearly with radius (equal resistance per turn) between ID and OD.
    """
    steps_per_turn = 64
    n_steps = max(64, int(math.ceil(turns * steps_per_turn)))
    # Ensure exact integer step per turn when turns >= 1 so recurrence r(t+1) is exact!
    if turns >= 1.0:
        # Pick integer steps_per_turn and exact step dt = 1 / steps_per_turn
        dt = 1.0 / steps_per_turn
        full_steps = int(math.floor(turns * steps_per_turn))
        ts = [i * dt for i in range(full_steps + 1)]
        if turns - ts[-1] > 1e-9:
            ts.append(turns)
    else:
        dt = turns / n_steps
        ts = [i * dt for i in range(n_steps + 1)]

    if width_mode == TraceWidthMode.CONSTANT:
        r0 = inner_diameter_mm / 2.0
        pitch = constant_width_mm + spacing_mm
        radii = [r0 + t * pitch for t in ts]
        widths = [constant_width_mm for _ in ts]
        return RadialWidthProfile(turns=turns, ts=ts, radii=radii, widths=widths)

    r_in = inner_diameter_mm / 2.0
    r_out = outer_diameter_mm / 2.0
    if r_out <= r_in:
        raise SpiralValidationError(
            f"Outer diameter ({outer_diameter_mm:.2f} mm) must be greater than "
            f"inner diameter ({inner_diameter_mm:.2f} mm)."
        )

    # Check minimum physical feasibility using constant min_width_mm
    min_required_outer_r = r_in + (turns + 1.0) * min_width_mm + turns * spacing_mm
    if r_out < min_required_outer_r - 1e-6:
        raise SpiralValidationError(
            f"{turns:g} turns with min width {min_width_mm:.2f} mm and spacing "
            f"{spacing_mm:.2f} mm require Outer Diameter >= "
            f"{2.0 * min_required_outer_r:.2f} mm (currently {outer_diameter_mm:.2f} mm)."
        )

    exponent = 0.5 if width_mode == TraceWidthMode.VARIABLE_OPTIMAL_DCR else 1.0

    def build_radii_for_widths(widths_arr: list[float]) -> list[float]:
        """Build exact clearance-preserving centerline radii from widths_arr."""
        radii_arr = [0.0] * len(ts)
        radii_arr[0] = r_in + widths_arr[0] / 2.0

        if turns < 1.0:
            for i in range(1, len(ts)):
                step_dt = ts[i] - ts[i - 1]
                radii_arr[i] = radii_arr[i - 1] + (
                    0.5 * (widths_arr[i - 1] + widths_arr[i]) + spacing_mm
                ) * step_dt
            return radii_arr

        # Turn 0 -> 1: integrate smoothly with exact target endpoint
        # r(1) = r(0) + (w(0) + w(1))/2 + spacing_mm
        # Raw trapezoidal integral of w(u) over [0, 1]:
        raw_int = 0.0
        for i in range(1, steps_per_turn + 1):
            raw_int += 0.5 * (widths_arr[i - 1] + widths_arr[i]) * dt
        target_delta = 0.5 * (widths_arr[0] + widths_arr[steps_per_turn]) + spacing_mm
        extra_per_unit = target_delta - (raw_int + spacing_mm)

        for i in range(1, steps_per_turn + 1):
            radii_arr[i] = radii_arr[i - 1] + (
                0.5 * (widths_arr[i - 1] + widths_arr[i]) + spacing_mm + extra_per_unit
            ) * dt

        # Turns >= 1: exact recurrence r(t) = r(t - 1) + (w(t - 1) + w(t))/2 + spacing
        for i in range(steps_per_turn + 1, len(ts)):
            if i < len(ts) - 1 or abs(ts[i] - i * dt) < 1e-12:
                prev_turn_idx = i - steps_per_turn
                radii_arr[i] = (
                    radii_arr[prev_turn_idx]
                    + 0.5 * (widths_arr[prev_turn_idx] + widths_arr[i])
                    + spacing_mm
                )
            else:
                # Fractional final sample: interpolate r(t - 1) and w(t - 1)
                t_prev = ts[i] - 1.0
                pos = t_prev / dt
                k0 = min(len(ts) - 2, int(math.floor(pos)))
                f = pos - k0
                r_prev = radii_arr[k0] + f * (radii_arr[k0 + 1] - radii_arr[k0])
                w_prev = widths_arr[k0] + f * (widths_arr[k0 + 1] - widths_arr[k0])
                radii_arr[i] = r_prev + 0.5 * (w_prev + widths_arr[i]) + spacing_mm
        return radii_arr

    if width_mode == TraceWidthMode.PLANAR_MAGNETICS:
        # Geometric turn-edge progression adapted from Donny Zimmanck,
        # python-planar-magnetics, planar_magnetics/windings/spirals.py (Apache-2.0).
        # The source uses N annular bands. Our continuous spiral has N+1
        # copper edge intersections on the terminal ray; use that budget and
        # preserve the original engine's clearance recurrence and fractional turns.
        log_q = math.log(r_out / r_in) / (turns + 1.0)
        weights = [math.exp(log_q * t) for t in ts]
        def evaluate(scale):
            w = [max(min_width_mm, scale*g-spacing_mm) for g in weights]
            r = build_radii_for_widths(w)
            return r[-1]+w[-1]/2, r, w
        lo, hi = 0.0, r_out-r_in+spacing_mm
        for _ in range(60):
            mid = (lo+hi)/2
            if evaluate(mid)[0] < r_out:
                lo=mid
            else:
                hi=mid
        _, r, w = evaluate((lo+hi)/2)
        return RadialWidthProfile(turns, ts, r, w)

    # Fixed-point iteration: update r(t) -> shape g(t) = r(t)^beta -> bisect lambda -> new r(t)
    radii = [r_in + (r_out - r_in) * (t / max(turns, 1e-9)) for t in ts]
    widths = [min_width_mm for _ in ts]

    for _ in range(16):
        weights = [max(r, 1e-4) ** exponent for r in radii]

        def outer_edge_for_scale(lam: float) -> float:
            w_try = [max(min_width_mm, lam * g) for g in weights]
            r_try = build_radii_for_widths(w_try)
            return r_try[-1] + w_try[-1] / 2.0

        lo = 0.0
        hi = max(1.0, (r_out - r_in) / max(min(weights), 1e-6))
        while outer_edge_for_scale(hi) < r_out:
            hi *= 2.0

        for _ in range(48):
            mid = 0.5 * (lo + hi)
            if outer_edge_for_scale(mid) < r_out:
                lo = mid
            else:
                hi = mid

        lam_opt = 0.5 * (lo + hi)
        widths = [max(min_width_mm, lam_opt * g) for g in weights]
        new_radii = build_radii_for_widths(widths)
        max_diff = max(abs(a - b) for a, b in zip(radii, new_radii))
        radii = new_radii
        if max_diff < 1e-9:
            break

    return RadialWidthProfile(turns=turns, ts=ts, radii=radii, widths=widths)


def validate_config(config: SpiralConfig) -> list[str]:
    """Validate configuration parameters and return non-fatal engineering warnings.

    Raises SpiralValidationError for invalid parameters that prevent generation.
    """
    if not math.isfinite(config.copper_weight_oz) or not 0 < config.copper_weight_oz <= 100:
        raise SpiralValidationError("Copper weight must be positive and at most 100 oz.")
    if not config.layers:
        raise SpiralValidationError("At least one copper layer must be configured.")

    active_layers = [layer for layer in config.layers if layer.turns > 0]
    if not active_layers:
        raise SpiralValidationError(
            "At least one layer must have a positive number of turns."
        )

    for layer in config.layers:
        if layer.turns < 0:
            raise SpiralValidationError(
                f"Turns for layer '{layer.layer_name}' cannot be negative ({layer.turns})."
            )

    if config.inner_diameter_mm <= 0:
        raise SpiralValidationError("Inner diameter must be greater than 0 mm.")
    if config.trace_spacing_mm <= 0:
        raise SpiralValidationError("Trace spacing must be greater than 0 mm.")
    if config.aspect_ratio <= 0:
        raise SpiralValidationError("Aspect ratio must be greater than 0.")
    if config.segments_per_turn < 8:
        raise SpiralValidationError("Segments per turn must be at least 8.")

    if config.width_mode.is_variable:
        if config.outer_diameter_mm <= config.inner_diameter_mm:
            raise SpiralValidationError(
                f"Outer diameter ({config.outer_diameter_mm:.2f} mm) must be greater than "
                f"inner diameter ({config.inner_diameter_mm:.2f} mm)."
            )
        if config.min_trace_width_mm <= 0:
            raise SpiralValidationError("Minimum trace width must be greater than 0 mm.")
    else:
        if config.trace_width_mm <= 0:
            raise SpiralValidationError("Trace width must be greater than 0 mm.")

    needs_vias = (
        len(active_layers) > 1 and config.interconnect != InterconnectMode.INDEPENDENT
    )
    if needs_vias:
        if config.via_diameter_mm <= 0 or config.via_drill_mm <= 0:
            raise SpiralValidationError(
                "Via diameter and drill must be greater than 0 mm."
            )
        if config.via_drill_mm >= config.via_diameter_mm:
            raise SpiralValidationError(
                "Via drill diameter must be strictly smaller than via pad diameter."
            )

    warnings: list[str] = []
    min_w_check = (
        config.min_trace_width_mm
        if config.width_mode.is_variable
        else config.trace_width_mm
    )
    if min_w_check < 0.1:
        warnings.append(
            f"Minimum trace width ({min_w_check:.3f} mm) is below typical 0.10 mm fab limits."
        )
    if config.trace_spacing_mm < 0.1:
        warnings.append(
            f"Trace spacing ({config.trace_spacing_mm:.3f} mm) is below typical 0.10 mm fab limits."
        )

    if needs_vias:
        annular_ring = (config.via_diameter_mm - config.via_drill_mm) / 2.0
        if annular_ring < 0.1:
            warnings.append(
                f"Via annular ring ({annular_ring:.3f} mm) is below typical 0.10 mm fab limits."
            )

        r_in_min = (config.inner_diameter_mm / 2.0) * min(1.0, config.aspect_ratio)
        if (
            config.interconnect == InterconnectMode.SERIES
            and len(active_layers) > 2
            and config.via_span == ViaSpanMode.THROUGH
        ):
            inner_via_count = math.ceil((len(active_layers) - 1) / 2)
            # In variable mode, inner copper edge is already at ID/2 so clear inside ID/2!
            edge_allowance = (
                0.0 if config.width_mode.is_variable else config.trace_width_mm / 2.0
            )
            clearance_offset = (
                edge_allowance
                + config.trace_spacing_mm
                + config.via_diameter_mm / 2.0
            )
            r_via_ring = r_in_min - clearance_offset
            min_via_center_spacing = config.via_diameter_mm + config.trace_spacing_mm
            min_ring_required = (
                0.0
                if inner_via_count == 1
                else min_via_center_spacing
                / (2.0 * math.sin(math.pi / inner_via_count))
            )
            if r_via_ring < min_ring_required:
                min_inner_d = 2.0 * (
                    (min_ring_required + clearance_offset)
                    / min(1.0, config.aspect_ratio)
                )
                warnings.append(
                    f"Inner diameter ({config.inner_diameter_mm:.2f} mm) is tight for "
                    f"{inner_via_count} staggered through-hole inner vias; recommend "
                    f">= {min_inner_d:.2f} mm or switch to Blind/Buried vias."
                )
        else:
            min_inner_r = config.via_diameter_mm / 2.0 + config.trace_spacing_mm
            if r_in_min < min_inner_r:
                warnings.append(
                    f"Inner diameter ({config.inner_diameter_mm:.2f} mm) is tight for "
                    f"{config.via_diameter_mm:.2f} mm via pads."
                )

    return warnings


def _rotate_and_translate(
    pt: Point2D, angle_rad: float, center: Point2D
) -> Point2D:
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    rx = pt.x * cos_a - pt.y * sin_a
    ry = pt.x * sin_a + pt.y * cos_a
    return Point2D(center.x + rx, center.y + ry)


def _dist(a: Point2D, b: Point2D) -> float:
    return math.hypot(b.x - a.x, b.y - a.y)


def _intersect_lines(
    n1: tuple[float, float],
    d1: float,
    n2: tuple[float, float],
    d2: float,
) -> Point2D:
    """Solve n1 . x = d1 and n2 . x = d2."""
    det = n1[0] * n2[1] - n1[1] * n2[0]
    x = (d1 * n2[1] - d2 * n1[1]) / det
    y = (n1[0] * d2 - n2[0] * d1) / det
    return Point2D(x, y)


def _generate_circular_local(
    profile: RadialWidthProfile,
    aspect_ratio: float,
    dir_sign: int,
    segments_per_turn: int,
) -> tuple[list[Point2D], list[float]]:
    """Generate Archimedean spiral (points, segment_widths) inner -> outer."""
    turns = profile.turns
    r0_base = profile.inner_radius
    extra_y = r0_base * (aspect_ratio - 1.0)
    total_steps = max(4, int(math.ceil(turns * segments_per_turn)))

    pts: list[Point2D] = []
    seg_widths: list[float] = []
    for step in range(total_steps + 1):
        t = turns * (step / total_steps)
        theta = dir_sign * 2.0 * math.pi * t
        r, _ = profile.sample(t)
        a = r
        b = max(1e-4, r + extra_y)
        pts.append(Point2D(a * math.cos(theta), b * math.sin(theta)))

    for step in range(total_steps):
        t_mid = turns * ((step + 0.5) / total_steps)
        _, w_mid = profile.sample(t_mid)
        seg_widths.append(w_mid)

    return pts, seg_widths


def _generate_square_local(
    profile: RadialWidthProfile,
    aspect_ratio: float,
    dir_sign: int,
) -> tuple[list[Point2D], list[float]]:
    """Generate Manhattan square/rectangular spiral (points, segment_widths) inner -> outer.

    Each side q sits at centerline offset r(t_q) with exact width w(t_q) so every
    pair of parallel adjacent traces maintains exact copper-to-copper spacing.
    Starts at (+r(0), 0) so CW and CCW layers share the exact inner point.
    """
    turns = profile.turns
    r0_base = profile.inner_radius
    extra_y = r0_base * (aspect_ratio - 1.0)

    def side_rx(t: float) -> float:
        r, _ = profile.sample(t)
        return r

    def side_ry(t: float) -> float:
        r, _ = profile.sample(t)
        return max(1e-4, r + extra_y)

    # Milestones per turn k = 0, 1, 2, ...:
    #   Edge 0a (Right lower half, t=k):    x = +rx(k),       y: 0 -> +ry(k+0.25)
    #   Edge 1  (Bottom, t=k+0.25):         y = +ry(k+0.25),  x: +rx(k) -> -rx(k+0.5)
    #   Edge 2  (Left, t=k+0.50):           x = -rx(k+0.50),  y: +ry(k+0.25) -> -ry(k+0.75)
    #   Edge 3  (Top, t=k+0.75):            y = -ry(k+0.75),  x: -rx(k+0.50) -> +rx(k+1.0)
    #   Edge 0b (Right upper half, t=k+1):  x = +rx(k+1.0),   y: -ry(k+0.75) -> 0
    # Note: In constant mode r(t) = r0 + t*p; using discrete turn offsets for constant
    # mode keeps exact integer-pitch alignment, while continuous sampling handles variable width!
    is_const = abs(profile.max_width - profile.min_width) < 1e-9

    milestones: list[tuple[float, Point2D, float]] = [
        (0.0, Point2D(side_rx(0.0), 0.0), profile.widths[0])
    ]
    max_k = int(math.ceil(turns)) + 1
    for k in range(max_k):
        if is_const:
            rx0 = side_rx(float(k))
            ry0 = side_ry(float(k))
            rx1 = side_rx(float(k + 1))
            w_r0 = profile.widths[0]
            w_b = w_l = w_t = w_r1 = w_r0
            milestones.extend(
                [
                    (k + 0.125, Point2D(rx0, ry0), w_r0),
                    (k + 0.375, Point2D(-rx0, ry0), w_b),
                    (k + 0.625, Point2D(-rx0, -ry0), w_l),
                    (k + 0.875, Point2D(rx1, -ry0), w_t),
                    (k + 1.000, Point2D(rx1, 0.0), w_r1),
                ]
            )
        else:
            rx_r0, w_r0 = profile.sample(float(k))
            ry_b_r, w_b = profile.sample(k + 0.25)
            ry_b = max(1e-4, ry_b_r + extra_y)
            rx_l, w_l = profile.sample(k + 0.50)
            ry_t_r, w_t = profile.sample(k + 0.75)
            ry_t = max(1e-4, ry_t_r + extra_y)
            rx_r1, w_r1 = profile.sample(float(k + 1))
            milestones.extend(
                [
                    (k + 0.125, Point2D(rx_r0, ry_b), w_r0),
                    (k + 0.375, Point2D(-rx_l, ry_b), w_b),
                    (k + 0.625, Point2D(-rx_l, -ry_t), w_l),
                    (k + 0.875, Point2D(rx_r1, -ry_t), w_t),
                    (k + 1.000, Point2D(rx_r1, 0.0), w_r1),
                ]
            )

    pts: list[Point2D] = [milestones[0][1]]
    seg_widths: list[float] = []
    for (t_prev, p_prev, _), (t_curr, p_curr, w_edge) in zip(
        milestones, milestones[1:]
    ):
        if turns >= t_curr - 1e-12:
            pts.append(p_curr)
            seg_widths.append(w_edge)
            if abs(turns - t_curr) <= 1e-12:
                break
        else:
            frac = (turns - t_prev) / (t_curr - t_prev)
            pts.append(
                Point2D(
                    p_prev.x + frac * (p_curr.x - p_prev.x),
                    p_prev.y + frac * (p_curr.y - p_prev.y),
                )
            )
            seg_widths.append(w_edge)
            break

    # Collapse collinear segments only when they share the same width
    cleaned_pts: list[Point2D] = [pts[0]]
    cleaned_w: list[float] = []
    for pt, w in zip(pts[1:], seg_widths):
        if len(cleaned_pts) >= 2 and abs(cleaned_w[-1] - w) < 1e-6:
            p1, p2 = cleaned_pts[-2], cleaned_pts[-1]
            cross = (p2.x - p1.x) * (pt.y - p2.y) - (p2.y - p1.y) * (pt.x - p2.x)
            if abs(cross) < 1e-9:
                cleaned_pts[-1] = pt
                continue
        cleaned_pts.append(pt)
        cleaned_w.append(w)

    if dir_sign < 0:
        cleaned_pts = [Point2D(p.x, -p.y) for p in cleaned_pts]
    return cleaned_pts, cleaned_w


def _generate_octagonal_local(
    profile: RadialWidthProfile,
    aspect_ratio: float,
    dir_sign: int,
) -> tuple[list[Point2D], list[float]]:
    """Generate 8-sided (45-degree corner) octagonal spiral (points, segment_widths).

    Uses support lines n_m . x = d_m with d_m = r(m/8) and width w_m = w(m/8),
    preserving exact perpendicular spacing between every parallel adjacent side.
    """
    turns = profile.turns
    hx = profile.inner_radius
    hy = hx * aspect_ratio
    r_min = min(hx, hy)
    ex = hx - r_min
    ey = hy - r_min

    normals: list[tuple[float, float]] = []
    for m in range(8):
        angle = m * (math.pi / 4.0)
        normals.append((math.cos(angle), math.sin(angle)))

    def apothem_and_width(m: int) -> tuple[float, float]:
        nx, ny = normals[m % 8]
        r_m, w_m = profile.sample(m / 8.0)
        # Shift by aspect-ratio elongation relative to inner radius
        d_m = (r_m - hx) + r_min + abs(nx) * ex + abs(ny) * ey
        return d_m, w_m

    def corner(m: int) -> Point2D:
        d1, _ = apothem_and_width(m)
        d2, _ = apothem_and_width(m + 1)
        return _intersect_lines(normals[m % 8], d1, normals[(m + 1) % 8], d2)

    milestones: list[tuple[float, Point2D, float]] = [
        (0.0, Point2D(hx, 0.0), profile.widths[0])
    ]
    max_k = int(math.ceil(turns)) + 1
    for k in range(max_k):
        base_m = 8 * k
        for step in range(8):
            t_corner = k + (2 * step + 1) / 16.0
            _, w_edge = apothem_and_width(base_m + step)
            milestones.append((t_corner, corner(base_m + step), w_edge))
        d_end, w_end = apothem_and_width(base_m + 8)
        milestones.append((k + 1.0, Point2D(d_end, 0.0), w_end))

    pts: list[Point2D] = [milestones[0][1]]
    seg_widths: list[float] = []
    for (t_prev, p_prev, _), (t_curr, p_curr, w_edge) in zip(
        milestones, milestones[1:]
    ):
        if turns >= t_curr - 1e-12:
            pts.append(p_curr)
            seg_widths.append(w_edge)
            if abs(turns - t_curr) <= 1e-12:
                break
        else:
            frac = (turns - t_prev) / (t_curr - t_prev)
            pts.append(
                Point2D(
                    p_prev.x + frac * (p_curr.x - p_prev.x),
                    p_prev.y + frac * (p_curr.y - p_prev.y),
                )
            )
            seg_widths.append(w_edge)
            break

    cleaned_pts: list[Point2D] = [pts[0]]
    cleaned_w: list[float] = []
    for pt, w in zip(pts[1:], seg_widths):
        if len(cleaned_pts) >= 2 and abs(cleaned_w[-1] - w) < 1e-6:
            p1, p2 = cleaned_pts[-2], cleaned_pts[-1]
            cross = (p2.x - p1.x) * (pt.y - p2.y) - (p2.y - p1.y) * (pt.x - p2.x)
            if abs(cross) < 1e-9:
                cleaned_pts[-1] = pt
                continue
        cleaned_pts.append(pt)
        cleaned_w.append(w)

    if dir_sign < 0:
        cleaned_pts = [Point2D(p.x, -p.y) for p in cleaned_pts]
    return cleaned_pts, cleaned_w


def _generate_single_layer_path(
    shape: SpiralShape,
    profile: RadialWidthProfile,
    aspect_ratio: float,
    dir_sign: int,
    start_angle_rad: float,
    center: Point2D,
    segments_per_turn: int,
) -> tuple[list[Point2D], list[float]]:
    """Generate world-space (points, segment_widths) for a single layer (inner -> outer)."""
    if shape == SpiralShape.CIRCULAR:
        local_pts, widths = _generate_circular_local(
            profile, aspect_ratio, dir_sign, segments_per_turn
        )
    elif shape == SpiralShape.SQUARE:
        local_pts, widths = _generate_square_local(profile, aspect_ratio, dir_sign)
    elif shape == SpiralShape.OCTAGONAL:
        local_pts, widths = _generate_octagonal_local(profile, aspect_ratio, dir_sign)
    else:
        raise SpiralValidationError(f"Unsupported spiral shape: {shape}")

    world_pts = [
        _rotate_and_translate(pt, start_angle_rad, center) for pt in local_pts
    ]
    return world_pts, widths


def _path_to_tracks(
    points: list[Point2D],
    seg_widths: list[float],
    layer: LayerWindingSpec,
) -> list[TrackSegment]:
    tracks: list[TrackSegment] = []
    for a, b, w in zip(points, points[1:], seg_widths):
        if _dist(a, b) > 1e-6:
            tracks.append(
                TrackSegment(
                    start=a,
                    end=b,
                    width_mm=w,
                    layer_id=layer.layer_id,
                    layer_name=layer.layer_name,
                )
            )
    return tracks


def _append_points(
    pts: list[Point2D], widths: list[float], extra_pts: list[Point2D], width_mm: float
) -> None:
    for pt in extra_pts:
        if _dist(pts[-1], pt) > 1e-6:
            pts.append(pt)
            widths.append(width_mm)


def _prepend_points(
    pts: list[Point2D], widths: list[float], prefix_pts: list[Point2D], width_mm: float
) -> None:
    if not prefix_pts:
        return
    new_pts: list[Point2D] = []
    new_w: list[float] = []
    for pt in prefix_pts:
        if not new_pts or _dist(new_pts[-1], pt) > 1e-6:
            new_pts.append(pt)
    if _dist(new_pts[-1], pts[0]) <= 1e-6:
        new_pts.pop()
    if not new_pts:
        return
    new_w = [width_mm] * len(new_pts)
    pts[:0] = new_pts
    widths[:0] = new_w


def _outer_arc_points(
    center: Point2D,
    radius_x: float,
    radius_y: float,
    angle_start: float,
    angle_end: float,
    step_deg: float = 10.0,
) -> list[Point2D]:
    """Generate smooth perimeter arc points along an ellipse outside the winding."""
    delta = (angle_end - angle_start + math.pi) % (2.0 * math.pi) - math.pi
    if abs(delta) < 1e-6:
        return [
            Point2D(
                center.x + radius_x * math.cos(angle_start),
                center.y + radius_y * math.sin(angle_start),
            )
        ]
    steps = max(2, int(math.ceil(abs(math.degrees(delta)) / step_deg)))
    return [
        Point2D(
            center.x + radius_x * math.cos(angle_start + delta * (i / steps)),
            center.y + radius_y * math.sin(angle_start + delta * (i / steps)),
        )
        for i in range(steps + 1)
    ]


def _point_angle(center: Point2D, pt: Point2D) -> float:
    return math.atan2(pt.y - center.y, pt.x - center.x)


def _max_outer_edge_radius(
    layer_paths: list[tuple[list[Point2D], list[float]]], center: Point2D
) -> float:
    """Return maximum radial distance including half trace width across all layers."""
    max_r = 0.0
    for pts, widths in layer_paths:
        for i, p in enumerate(pts):
            w_local = widths[min(i, len(widths) - 1)] if widths else 0.0
            max_r = max(max_r, math.hypot(p.x - center.x, p.y - center.y) + w_local / 2.0)
    return max_r


def _estimate_inductance_uh(
    config: SpiralConfig,
    active_layers: list[LayerWindingSpec],
    outer_d_mm: float,
) -> float:
    """Estimate inductance in microhenries using Mohan's Modified Wheeler formula."""
    d_in = config.inner_diameter_mm * math.sqrt(config.aspect_ratio)
    d_out = max(outer_d_mm, d_in + config.trace_spacing_mm)
    d_avg_m = 0.5 * (d_in + d_out) * 1e-3
    fill_ratio = (d_out - d_in) / (d_out + d_in) if (d_out + d_in) > 0 else 0.0

    k1, k2 = {
        SpiralShape.SQUARE: (2.34, 2.75),
        SpiralShape.OCTAGONAL: (2.25, 3.55),
        SpiralShape.CIRCULAR: (2.25, 3.55),
    }[config.shape]

    if config.interconnect == InterconnectMode.SERIES:
        n_total = sum(layer.turns for layer in active_layers)
        if len(active_layers) > 1:
            sum_n2 = sum(layer.turns**2 for layer in active_layers)
            cross = n_total**2 - sum_n2
            n_eff_sq = sum_n2 + 0.85 * cross
        else:
            n_eff_sq = n_total**2
        inductance_h = k1 * _MU_0 * n_eff_sq * d_avg_m / (1.0 + k2 * fill_ratio)
    elif config.interconnect == InterconnectMode.PARALLEL:
        n_avg = sum(layer.turns for layer in active_layers) / len(active_layers)
        inductance_h = k1 * _MU_0 * (n_avg**2) * d_avg_m / (1.0 + k2 * fill_ratio)
    else:
        inductance_h = sum(
            k1 * _MU_0 * (layer.turns**2) * d_avg_m / (1.0 + k2 * fill_ratio)
            for layer in active_layers
        )

    return inductance_h * 1e6


def _layer_dcr_ohm(layer_tracks: list[TrackSegment], thickness_um: float = 35.0) -> float:
    """Estimate DC resistance by summing individual copper segment resistances."""
    total_r = 0.0
    for seg in layer_tracks:
        length_m = _dist(seg.start, seg.end) * 1e-3
        area_m2 = (seg.width_mm * 1e-3) * thickness_um * 1e-6
        if area_m2 > 0:
            total_r += _COPPER_RESISTIVITY_OHM_M * length_m / area_m2
    return total_r


def _compute_constant_window_dcr_baseline(
    config: SpiralConfig, active_layers: list[LayerWindingSpec]
) -> float:
    """Compute DCR of an equivalent constant-width spiral in the same ID-OD window."""
    r_in = config.inner_diameter_mm / 2.0
    r_out = config.outer_diameter_mm / 2.0
    layer_res: list[float] = []
    for layer in active_layers:
        n = layer.turns
        w_const = ((r_out - r_in) - n * config.trace_spacing_mm) / (n + 1.0)
        if w_const <= 0:
            return 0.0
        # Exact path length of constant-width layer in [r_in + w/2, r_out - w/2]
        r_avg = 0.5 * ((r_in + w_const / 2.0) + (r_out - w_const / 2.0))
        perim_factor = {
            SpiralShape.CIRCULAR: 2.0 * math.pi,
            SpiralShape.OCTAGONAL: 8.0 * 2.0 * math.tan(math.pi / 8.0),
            SpiralShape.SQUARE: 8.0,
        }[config.shape]
        # Account for aspect ratio elongation on Y
        extra_y = (r_in + w_const / 2.0) * (config.aspect_ratio - 1.0)
        length_mm = n * (perim_factor * r_avg + 4.0 * extra_y)
        area_m2 = (w_const * 1e-3) * config.copper_for_layer(layer.layer_id)[0] * 1e-6
        layer_res.append(_COPPER_RESISTIVITY_OHM_M * (length_mm * 1e-3) / area_m2)

    if not layer_res:
        return 0.0
    if config.interconnect == InterconnectMode.PARALLEL:
        return 1.0 / sum(1.0 / r for r in layer_res if r > 0)
    return sum(layer_res)


def generate_spiral_winding(config: SpiralConfig) -> WindingGeometry:
    """Generate complete multi-layer spiral tracks, stitching vias, and metrics."""
    if config.repository_outline:
        from .repository_outline import generate_repository_winding
        return generate_repository_winding(config)
    warnings = validate_config(config)
    active_layers = [layer for layer in config.layers if layer.turns > 0]
    center = Point2D(config.center_x_mm, config.center_y_mm)
    base_dir_sign = 1 if config.direction == WindingDirection.CW else -1
    base_angle_rad = math.radians(config.start_angle_deg)

    # Solve per-layer radial & width profile (each layer can have different turns!)
    profiles: list[RadialWidthProfile] = [
        solve_radial_width_profile(
            turns=layer.turns,
            inner_diameter_mm=config.inner_diameter_mm,
            outer_diameter_mm=config.outer_diameter_mm,
            spacing_mm=config.trace_spacing_mm,
            width_mode=config.width_mode,
            constant_width_mm=config.trace_width_mm,
            min_width_mm=config.min_trace_width_mm,
        )
        for layer in active_layers
    ]

    tracks: list[TrackSegment] = []
    vias: list[ViaPlacement] = []
    per_layer_tracks: list[list[TrackSegment]] = []

    if config.interconnect == InterconnectMode.INDEPENDENT:
        all_paths: list[tuple[list[Point2D], list[float]]] = []
        for layer, prof in zip(active_layers, profiles):
            pts, seg_w = _generate_single_layer_path(
                shape=config.shape,
                profile=prof,
                aspect_ratio=config.aspect_ratio,
                dir_sign=base_dir_sign,
                start_angle_rad=base_angle_rad,
                center=center,
                segments_per_turn=config.segments_per_turn,
            )
            all_paths.append((pts, seg_w))
            layer_tracks = _path_to_tracks(pts, seg_w, layer)
            per_layer_tracks.append(layer_tracks)
            tracks.extend(layer_tracks)

        terminal_start = all_paths[0][0][0] if all_paths else None
        terminal_end = all_paths[-1][0][-1] if all_paths else None

    elif config.interconnect == InterconnectMode.PARALLEL:
        all_paths = []
        for prof in profiles:
            pts, seg_w = _generate_single_layer_path(
                shape=config.shape,
                profile=prof,
                aspect_ratio=config.aspect_ratio,
                dir_sign=base_dir_sign,
                start_angle_rad=base_angle_rad,
                center=center,
                segments_per_turn=config.segments_per_turn,
            )
            all_paths.append((pts, seg_w))

        # Inner shared via: align to innermost start point (connect any wider-turn layer radially)
        inner_pt = min(
            (pts[0] for pts, _ in all_paths),
            key=lambda p: _dist(center, p),
        )
        if len(active_layers) > 1:
            for pts, seg_w in all_paths:
                if _dist(pts[0], inner_pt) > 1e-6:
                    _prepend_points(pts, seg_w, [inner_pt], seg_w[0])
            vias.append(
                ViaPlacement(
                    position=inner_pt,
                    diameter_mm=config.via_diameter_mm,
                    drill_mm=config.via_drill_mm,
                    start_layer_id=active_layers[0].layer_id,
                    end_layer_id=active_layers[-1].layer_id,
                    is_through=True,
                    label="Inner Parallel Terminal",
                )
            )

        # Outer shared via
        outer_endpoints = [pts[-1] for pts, _ in all_paths]
        all_same_outer = all(
            _dist(outer_endpoints[0], p) < 1e-3 for p in outer_endpoints
        )

        if len(active_layers) > 1 and all_same_outer:
            outer_pt = outer_endpoints[0]
            vias.append(
                ViaPlacement(
                    position=outer_pt,
                    diameter_mm=config.via_diameter_mm,
                    drill_mm=config.via_drill_mm,
                    start_layer_id=active_layers[0].layer_id,
                    end_layer_id=active_layers[-1].layer_id,
                    is_through=True,
                    label="Outer Parallel Terminal",
                )
            )
        elif len(active_layers) > 1:
            max_edge_r = _max_outer_edge_radius(all_paths, center)
            via_margin = config.trace_spacing_mm + config.via_diameter_mm / 2.0
            r_outer_ring = max_edge_r + via_margin
            longest_idx = max(
                range(len(active_layers)), key=lambda i: active_layers[i].turns
            )
            target_angle = _point_angle(center, all_paths[longest_idx][0][-1])
            outer_pt = Point2D(
                center.x + r_outer_ring * math.cos(target_angle),
                center.y + r_outer_ring * math.sin(target_angle),
            )
            for pts, seg_w in all_paths:
                end_pt = pts[-1]
                end_w = seg_w[-1]
                end_angle = _point_angle(center, end_pt)
                ring_entry = Point2D(
                    center.x + r_outer_ring * math.cos(end_angle),
                    center.y + r_outer_ring * math.sin(end_angle),
                )
                bridge = [ring_entry]
                if abs(end_angle - target_angle) > 1e-4:
                    arc_pts = _outer_arc_points(
                        center, r_outer_ring, r_outer_ring, end_angle, target_angle
                    )
                    bridge.extend(arc_pts[1:])
                bridge.append(outer_pt)
                _append_points(pts, seg_w, bridge, end_w)

            vias.append(
                ViaPlacement(
                    position=outer_pt,
                    diameter_mm=config.via_diameter_mm,
                    drill_mm=config.via_drill_mm,
                    start_layer_id=active_layers[0].layer_id,
                    end_layer_id=active_layers[-1].layer_id,
                    is_through=True,
                    label="Outer Parallel Terminal",
                )
            )
        else:
            outer_pt = outer_endpoints[0]

        for layer, (pts, seg_w) in zip(active_layers, all_paths):
            layer_tracks = _path_to_tracks(pts, seg_w, layer)
            per_layer_tracks.append(layer_tracks)
            tracks.extend(layer_tracks)

        terminal_start = inner_pt
        terminal_end = outer_pt

    else:
        # SERIES mode: additive magnetic flux across all layers!
        n_layers = len(active_layers)
        use_through_stagger = (
            n_layers > 2 and config.via_span == ViaSpanMode.THROUGH
        )
        inner_pair_count = max(1, math.ceil((n_layers - 1) / 2))

        pair_angles: list[float] = []
        for pair_idx in range(math.ceil(n_layers / 2)):
            if use_through_stagger:
                stagger = pair_idx * (2.0 * math.pi / inner_pair_count)
                pair_angles.append(base_angle_rad + stagger)
            else:
                pair_angles.append(base_angle_rad)

        flow_paths: list[tuple[list[Point2D], list[float]]] = []
        for idx, prof in enumerate(profiles):
            pair_idx = idx // 2
            angle_rad = pair_angles[pair_idx]
            if idx % 2 == 0:
                pts_io, w_io = _generate_single_layer_path(
                    shape=config.shape,
                    profile=prof,
                    aspect_ratio=config.aspect_ratio,
                    dir_sign=-base_dir_sign,
                    start_angle_rad=angle_rad,
                    center=center,
                    segments_per_turn=config.segments_per_turn,
                )
                flow_paths.append((list(reversed(pts_io)), list(reversed(w_io))))
            else:
                pts_io, w_io = _generate_single_layer_path(
                    shape=config.shape,
                    profile=prof,
                    aspect_ratio=config.aspect_ratio,
                    dir_sign=base_dir_sign,
                    start_angle_rad=angle_rad,
                    center=center,
                    segments_per_turn=config.segments_per_turn,
                )
                flow_paths.append((pts_io, w_io))

        max_edge_r = _max_outer_edge_radius(flow_paths, center)
        outer_via_margin = config.trace_spacing_mm + config.via_diameter_mm / 2.0
        r_outer_via_ring = max_edge_r + outer_via_margin

        used_outer_via_angles: list[float] = []
        min_outer_angle_sep = (
            (config.via_diameter_mm + config.trace_spacing_mm)
            / max(r_outer_via_ring, 0.5)
        )

        for idx in range(n_layers - 1):
            curr_layer = active_layers[idx]
            next_layer = active_layers[idx + 1]
            curr_pts, curr_w = flow_paths[idx]
            next_pts, next_w = flow_paths[idx + 1]

            if idx % 2 == 0:
                # INNER transition
                c_end = curr_pts[-1]
                n_start = next_pts[0]
                if not use_through_stagger:
                    # Place inner via at the innermost of the two endpoints so radial bridge stays clear
                    via_pt = (
                        c_end
                        if _dist(center, c_end) <= _dist(center, n_start)
                        else n_start
                    )
                    if _dist(curr_pts[-1], via_pt) > 1e-6:
                        _append_points(curr_pts, curr_w, [via_pt], curr_w[-1])
                    if _dist(next_pts[0], via_pt) > 1e-6:
                        _prepend_points(next_pts, next_w, [via_pt], next_w[0])
                else:
                    in_angle = _point_angle(center, c_end)
                    # Clear inside the innermost copper edge of ALL layers
                    inner_edge_r = (
                        config.inner_diameter_mm / 2.0
                        if config.width_mode.is_variable
                        else _dist(center, c_end) - curr_w[-1] / 2.0
                    )
                    r_via = max(
                        0.0,
                        inner_edge_r
                        - (config.trace_spacing_mm + config.via_diameter_mm / 2.0),
                    )
                    via_pt = Point2D(
                        center.x + r_via * math.cos(in_angle),
                        center.y + r_via * math.sin(in_angle),
                    )
                    _append_points(curr_pts, curr_w, [via_pt], curr_w[-1])
                    _prepend_points(next_pts, next_w, [via_pt], next_w[0])

                vias.append(
                    ViaPlacement(
                        position=via_pt,
                        diameter_mm=config.via_diameter_mm,
                        drill_mm=config.via_drill_mm,
                        start_layer_id=curr_layer.layer_id,
                        end_layer_id=next_layer.layer_id,
                        is_through=(config.via_span == ViaSpanMode.THROUGH),
                        label=f"Inner Via {curr_layer.layer_name} -> {next_layer.layer_name}",
                    )
                )
            else:
                # OUTER transition
                out_end = curr_pts[-1]
                next_start = next_pts[0]
                out_angle = _point_angle(center, out_end)
                next_angle = _point_angle(center, next_start)

                if (
                    config.via_span == ViaSpanMode.BLIND_BURIED
                    and _dist(out_end, next_start) < 1e-3
                ):
                    via_pt = out_end
                else:
                    via_angle = out_angle
                    for _ in range(36):
                        if all(
                            abs(
                                (via_angle - a + math.pi) % (2.0 * math.pi) - math.pi
                            )
                            >= min_outer_angle_sep
                            for a in used_outer_via_angles
                        ):
                            break
                        via_angle += min_outer_angle_sep * 1.1
                    used_outer_via_angles.append(via_angle)

                    if config.via_span == ViaSpanMode.BLIND_BURIED:
                        pair_max_r = max(
                            _dist(center, out_end) + curr_w[-1] / 2.0,
                            _dist(center, next_start) + next_w[0] / 2.0,
                        )
                        ring_r = (
                            pair_max_r
                            if abs(out_angle - next_angle) < 1e-3
                            else pair_max_r + outer_via_margin
                        )
                    else:
                        ring_r = r_outer_via_ring

                    via_pt = Point2D(
                        center.x + ring_r * math.cos(via_angle),
                        center.y + ring_r * math.sin(via_angle),
                    )

                    curr_ring_entry = Point2D(
                        center.x + ring_r * math.cos(out_angle),
                        center.y + ring_r * math.sin(out_angle),
                    )
                    curr_bridge = [curr_ring_entry]
                    if (
                        abs(
                            (via_angle - out_angle + math.pi) % (2.0 * math.pi)
                            - math.pi
                        )
                        > 1e-4
                    ):
                        curr_bridge.extend(
                            _outer_arc_points(
                                center, ring_r, ring_r, out_angle, via_angle
                            )[1:]
                        )
                    curr_bridge.append(via_pt)
                    _append_points(curr_pts, curr_w, curr_bridge, curr_w[-1])

                    next_ring_exit = Point2D(
                        center.x + ring_r * math.cos(next_angle),
                        center.y + ring_r * math.sin(next_angle),
                    )
                    prefix = [via_pt]
                    if (
                        abs(
                            (next_angle - via_angle + math.pi) % (2.0 * math.pi)
                            - math.pi
                        )
                        > 1e-4
                    ):
                        prefix.extend(
                            _outer_arc_points(
                                center, ring_r, ring_r, via_angle, next_angle
                            )[1:]
                        )
                    prefix.append(next_ring_exit)
                    _prepend_points(next_pts, next_w, prefix, next_w[0])

                vias.append(
                    ViaPlacement(
                        position=via_pt,
                        diameter_mm=config.via_diameter_mm,
                        drill_mm=config.via_drill_mm,
                        start_layer_id=curr_layer.layer_id,
                        end_layer_id=next_layer.layer_id,
                        is_through=(config.via_span == ViaSpanMode.THROUGH),
                        label=f"Outer Via {curr_layer.layer_name} -> {next_layer.layer_name}",
                    )
                )

        all_paths = flow_paths
        for layer, (pts, seg_w) in zip(active_layers, all_paths):
            layer_tracks = _path_to_tracks(pts, seg_w, layer)
            per_layer_tracks.append(layer_tracks)
            tracks.extend(layer_tracks)

        terminal_start = all_paths[0][0][0] if all_paths else None
        terminal_end = all_paths[-1][0][-1] if all_paths else None

    # Compute overall bounding box (accounting for per-segment widths) & metrics
    if tracks:
        min_x = min(min(t.start.x, t.end.x) - t.width_mm / 2.0 for t in tracks)
        max_x = max(max(t.start.x, t.end.x) + t.width_mm / 2.0 for t in tracks)
        min_y = min(min(t.start.y, t.end.y) - t.width_mm / 2.0 for t in tracks)
        max_y = max(max(t.start.y, t.end.y) + t.width_mm / 2.0 for t in tracks)
        outer_x = max_x - min_x
        outer_y = max_y - min_y
        min_w = min(t.width_mm for t in tracks)
        max_w = max(t.width_mm for t in tracks)
    else:
        outer_x = config.inner_diameter_mm
        outer_y = config.inner_diameter_mm * config.aspect_ratio
        min_w = max_w = config.trace_width_mm

    outer_equiv = 0.5 * (outer_x + outer_y)
    total_length_mm = sum(_dist(t.start, t.end) for t in tracks)
    inductance_uh = _estimate_inductance_uh(config, active_layers, outer_equiv)

    electrical = []
    for layer, lt in zip(active_layers, per_layer_tracks):
        thickness, source = config.copper_for_layer(layer.layer_id)
        resistance = _layer_dcr_ohm(lt, thickness)
        width = min((s.width_mm for s in lt), default=0.0)
        area = (width/0.0254)*(thickness/25.4)
        k = 0.048 if layer.layer_name in ("F.Cu", "B.Cu") else 0.024
        capacity = k * 20**0.44 * area**0.725
        electrical.append((layer.layer_name, thickness, source, resistance, capacity))
    if config.auto_copper_thickness and any(e[2]=="Fallback" for e in electrical):
        warnings.append("Missing physical copper thickness: manual fallback used on listed layers.")
    layer_res = [e[3] for e in electrical if e[3]>0]
    if not layer_res:
        dcr_ohm = 0.0
    elif config.interconnect == InterconnectMode.PARALLEL:
        dcr_ohm = 1.0 / sum(1.0 / r for r in layer_res if r > 0)
    else:
        dcr_ohm = sum(layer_res)

    if config.interconnect == InterconnectMode.PARALLEL and all(e[3]>0 for e in electrical):
        # DC current division according to branch conductance; first branch to
        # reach its estimated current limit sets total allowable current.
        ampacity_a = min(e[4]*e[3] for e in electrical)*sum(1/e[3] for e in electrical)
    else:
        ampacity_a = min((e[4] for e in electrical), default=0.0)
    if config.interconnect == InterconnectMode.INDEPENDENT:
        warnings.append("Independent layers: DCR sum and minimum ampacity are summaries, not a connected winding rating.")

    dcr_reduction_pct = 0.0
    if config.width_mode.is_variable and dcr_ohm > 0:
        baseline_dcr = _compute_constant_window_dcr_baseline(config, active_layers)
        if baseline_dcr > 0:
            dcr_reduction_pct = 100.0 * (baseline_dcr - dcr_ohm) / baseline_dcr

    metrics = WindingMetrics(
        layer_count=len(active_layers),
        total_turns=sum(layer.turns for layer in active_layers),
        turns_per_layer=[(layer.layer_name, layer.turns) for layer in active_layers],
        inner_diameter_mm=config.inner_diameter_mm,
        outer_diameter_x_mm=outer_x,
        outer_diameter_y_mm=outer_y,
        min_trace_width_mm=min_w,
        max_trace_width_mm=max_w,
        total_copper_length_mm=total_length_mm,
        segment_count=len(tracks),
        via_count=len(vias),
        estimated_inductance_uh=inductance_uh,
        estimated_dcr_ohm=dcr_ohm,
        estimated_ampacity_a=ampacity_a,
        dcr_reduction_pct=dcr_reduction_pct,
        warnings=warnings,
        layer_electrical=electrical,
    )

    return WindingGeometry(
        tracks=tracks,
        vias=vias,
        terminal_start=terminal_start,
        terminal_end=terminal_end,
        metrics=metrics,
    )
