# Spiral Winding Generator 1.4.0 (testing)

KiCad 10.99 IPC / Python plugin; PCM-installable update to Gemini's 1.0.0 package.

## Install or update

1. Close PCB Editor before updating. In KiCad's main window, open Plugin and Content Manager.
2. If a previous version (including Gemini 1.0.0 or 1.1.0) is installed, uninstall it first if PCM does not offer replacement (the identifier is deliberately unchanged to identify this as the same plugin). If the Claude plugin is also installed, disable or uninstall it to avoid confusing the two toolbar commands. These packages do not replace existing board geometry.
3. Select Install from File and choose the intact 1.4.0 PCM ZIP. Do not extract it first.
4. Apply pending changes, enable the KiCad API if prompted, and restart PCB Editor. Launch Spiral Winding Generator from the toolbar.

The plugin uses Claude's bundled kicad-python 0.9.3 IPC wrapper (MIT license included in vendor/kipy/LICENSE), wxPython 4.2, Shapely 2.x and the declared transport/protobuf dependencies. PCM should install these in its managed Python environment. Check KiCad's plugin log if installation or startup fails. This build is targeted at 10.99; native wxPython availability depends on the selected interpreter and platform. Linux may require wxGTK development libraries if no compatible wheel is available. This package has not been installed in a real KiCad session during development.

## New default: GitHub arc outline (1.4.0)

The checked **Use GitHub arc outline (zones, whole turns)** option uses the actual concentric arc-boundary equations and order from upstream `Spiral` in `planar_magnetics/windings/spirals.py` (radius=0, no corner fillets). Unlike the older continuous centerline taper, the turns have constant annular boundaries, straight connecting edges concentrated on one side, and flat, open inner and outer terminal edges. Arc endpoints and straight edges follow the source equations; arcs are discretized for KiCad zone polygons with a maximum chord sagitta of 0.001 mm (finer for small gaps). No rounded track caps or via bridges are added. Coordinates are rounded to nanometers at IPC serialization. Requested ID and OD are the source radii; the physical bounding width can differ slightly from OD because of the open terminal shape. Clearances are nominal and must be verified after zone fill.

- **No vias** on any layer in this mode, including between the start and end. Each layer is independent, even when a common net is assigned. The user connects terminals manually if needed. Both terminal edges are marked in the preview for visible layers. A center snap circle is still included.
- Exact upstream construction supports circular, whole-number turns only, unit aspect ratio, optimized geometric radii and zone output. Different integer counts per layer, rotation and winding direction remain available. Minimum annular width is checked without changing upstream radii. Fractional turns, square/octagonal/rectangular windings, other width modes, native tracks and optional series/parallel stitching remain available by **unchecking** GitHub outline. Legacy interconnection now defaults to Independent (no vias). The checkbox is explicit; unsupported inputs are rejected rather than silently approximated.
- The default is the unsmoothed upstream shape; optional upstream corner filleting is not implemented. This release does not replace previously inserted objects; regenerate the winding if needed.
- DCR follows the upstream full-annulus approximation, `sum(2*pi*rho / (t*ln(r_outer/r_inner)))`, using actual stackup or manual copper thickness per layer. Ampacity is the existing approximate IPC-2221 estimate using the narrowest annular width. Neither model captures current crowding at the transitions, via limits, temperature coupling or actual zone filling. Independent-layer sums are summaries, not connected circuit ratings. The comparison baseline uses equal annular widths within the same ID/OD and clearance.
- Offline tests compare the source equations and densely sampled source outline for turns 1–8, including flat terminal edges, no holes or closed loops, multiple layers, rotations, mirroring, stackup and copper weight, invalid settings, and real protobuf wrapper serialization of two zones with zero vias/tracks. Live KiCad installation, GUI and actual filled geometry are not verified.

## Configure and generate

The existing Gemini geometry modes and layer-turn logic are retained, with a new geometric progression profile as the default and fixes to one-turn and fractional-turn radial interpolation. The dialog is a native wx.Dialog port following Claude's wxPython construction (static boxes, flex grids, scrollable panels, standard buttons and buffered GraphicsContext drawing). The native OS toolkit controls the chrome and system theme; no custom web or Standex theme is applied.

- Choose Board Setup copper layers, visible copper layers or manual layer count.
- Edit total turns or uniform turns per layer; enable custom turns to select copper layers and enter different/fractional turns, distribute evenly or copy the first layer. Zero-turn rows remain supported.
- Choose circular, octagonal or square/rectangular shape, constant, original DCR taper, linear width or Planar Magnetics geometric taper, series, parallel or independent connections, CW/CCW direction, and through-hole or blind/buried vias.
- Enter ID/OD, trace width/minimum inner width, spacing, aspect ratio, rotation, circle resolution and via dimensions. The original constant-width mode derives OD; variable modes use the ID/OD profile.
- Enter center X/Y, select an existing net (or No Net), choose grouping and optional interactive move. Refresh reads the board layers, nets and physical copper thicknesses; Reset Defaults selects the GitHub outline, geometric taper and independent open terminals, automatic thickness detection and a 1 oz fallback.
- The preview supports individual layer visibility and combined overlay, via/drill, terminal markers, diameter guides, center, grid scale and estimated L, DCR, ampacity, trace length, width range and DCR savings. DCR and ampacity use the selected layer thicknesses; they are not recalculated from actual KiCad zone fill.

## Geometric taper and copper thickness (1.3.0)

**Planar Magnetics — geometric taper** remains selectable as the legacy centerline profile. In 1.4.0, the GitHub outline checkbox selects a different polygon construction by default. It adapts the geometric progression of turn radii from Donny Zimmanck's `python-planar-magnetics` (`planar_magnetics/windings/spirals.py`, Apache-2.0), which cites equation 10 of Knabben et al. The upstream integer-turn annular polygon generator is not imported wholesale: the progression is adapted to the existing continuous, fractional-turn centerline model and to its N+1 terminal-ray width intersections. The radius ratio is `q = (r_out/r_in) ** (1/(turns+1))`; the width profile is `max(min_width, scale*q**t - spacing)`. Bisection fits the requested radial ID/OD budget and the original recurrence maintains radial separation. The same profile feeds the existing circular, square/rectangular and octagonal constructors, vias, tracks and zones. The source polygon arcs and fillets are not reproduced exactly. This is a geometric taper, not a guarantee of globally minimum resistance or maximum ampacity. ID/OD are nominal profile bounds; segmented copper, non-circular corners and via bridges can differ. Existing modes remain selectable.

Under **Copper thickness and electrical estimates**:

- Auto: reads `board.get_stackup().layers` through IPC, using enabled copper layer IDs and converting the wrapper's nanometers to micrometers. Different physical thicknesses on different layers are retained. Click **Refresh from KiCad** after editing the physical stackup.
- Manual / fallback copper (oz): choose 0.25, 0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6 or Custom. With Auto enabled, this weight is used only on layers with missing or nonpositive thickness, explicitly identified as Fallback. Uncheck Auto to override all active layers. Nominal conversion is 35 micrometers/oz. This changes estimates, not Board Setup or actual fabrication copper.
- Summary: thickness, equivalent oz, source, DCR and ampacity for each active layer. Trace-only DCR uses copper resistivity 1.68e-8 ohm m at 20 C and sums segment length divided by cross-section. Series resistances sum; parallel uses branch conductance. The existing same-window constant-width comparison is approximate and uses the same layer thicknesses.
- Ampacity uses an IPC-2221-style empirical estimate at 20 C temperature rise, based on the narrowest segment in each branch and internal/external coefficients. Series uses the limiting layer; parallel uses estimated DC current division to find the first limiting branch. Independent mode reports the sum of separate resistances and minimum of separate current limits; consult the layer rows for actual individual estimates. The estimates exclude via barrel resistance/current limits, thermal coupling, plated thickness variations, AC losses and actual filled copper. They are not a validated thermal rating.

Source and license information: `THIRD_PARTY_NOTICES.md` and `licenses/Apache-2.0.txt`.

## Copper output selection

In Placement and net, choose **Place as: Copper zones** (default, same as 1.1.0) or **Copper tracks**. In legacy mode (GitHub outline unchecked), both use the shared centerline geometry engine, net, optional vias, grouping, interactive placement and center reference. The exact GitHub outline is zone-only because round-ended tracks cannot reproduce the original polygon. Reset Defaults restores Copper zones. The preview shows the common rounded copper envelope and reports the selected output item count. Closed-loop / disconnected-copper warnings apply to both modes.

Tracks mode creates one native KiCad Track per source segment with its own start/end, layer, width and selected net; no zones are created. Variable widths are preserved segment by segment. The refill checkbox is disabled in Tracks mode, and the adapter never requests a zone refill for Tracks mode even if the previous selection was checked. Verify connectivity and DRC; existing board copper is not checked by the generator. Tracks and zones are alternate generation representations, not an automatic conversion of previously placed windings.

## Zone output

For GitHub outline mode, the exporter uses the source arc boundary directly, sampled to a maximum 1 micrometer chord sagitta. In legacy mode, the exporter unions the rounded, individually widened copper segment envelopes into editable polygon outlines on each physical copper layer. In Zones mode it never creates Track objects. Typically one copper zone is created per active layer; multiple disjoint outlines are emitted separately and reported as a warning. Polygon holes are preserved and closed copper loops are flagged. Net selection is retained. Vias are absent in GitHub mode and independent legacy mode; stitching is opt-in in legacy mode. Zones use solid fill, solid connection and no island removal; minimum zone thickness is based on the smallest source width. Requested turn spacing is also used as local zone clearance. The polygon conversion uses rounded caps approximated by 12 edges per quadrant and nanometer coordinate precision. The preview draws the outlines that will be sent, not a simulation of the final KiCad fill.

By default, generation creates unfilled zone outlines; press **B** after positioning to refill all board zones. The optional refill checkbox requests the normal KiCad refill command immediately when interactive placement is off. Refill affects all board zones, not only the spiral. The initial generation is one undoable IPC transaction; interactive movement is a subsequent editor operation. Verify the filled copper, layer-to-layer continuity, no unintended same-net turn shortcuts, board-edge and existing copper clearance, and DRC before fabrication. A fill may alter or interrupt the winding due to nearby board objects or minimum-width constraints. For correct terminal connection, use an existing appropriate net. No Net mode remains available but needs extra connectivity verification. Separate circuit nets per independent layer are not added by this release; this matches Gemini's original single net selection.

## Center snap reference

Each winding includes a small unfilled native graphic circle on Dwgs.User centered at the exact configured coil coordinates. It is not copper, a hole, a pad or an electrical connection. When grouping is enabled the circle is included with the copper (tracks or zones) and vias. Make Dwgs.User visible and enable graphic snapping in PCB Editor preferences. Use the graphic circle's center as the snap point. For center-based placement, select the generated group and use the editor's Move with Reference command (when available for the selection), then choose the circle center. The IPC interactive-move method does not expose an explicit reference-point argument, so the automatic move is not guaranteed to attach the cursor at the coil center. Hide Dwgs.User or exclude it from fabrication plot outputs if the marker is not desired on documentation.

## Known limitations / validation

- Some four-layer tapered square/octagonal series configurations have pre-existing closed copper loops. The exporter warns before generation, but does not silently alter the winding. Adjust parameters and inspect actual connectivity. Gemini's parallel mode uses shared through-hole vias even if the blind/buried selector is set; series mode implements blind/buried. Via bridges may extend beyond the nominal OD. These are inherited limitations, not newly removed features.
- A new preview resource guard limits estimated segment count to 100,000. Duplicate active copper layers are rejected to avoid overlapping windings. Invalid numeric entries are rejected rather than using stale state.
- Tested offline: 16 unittest methods (12 legacy methods plus 4 GitHub-outline methods), including 36 shape/width/topology combinations, fractional/zero turns, center clearance, source-loop warning, layer/turn synchronization, 64 mocked IPC combinations (output mode, via type, grouping, move and refill), and rollback. Additional tests cover geometric progression, radial clearances, fractional turns, copper weight scaling, mixed stackups, missing thickness fallback, override and parallel current sharing. Mocked IPC tests serialize actual bundled protobuf wrapper objects but do not contact a board. Transport dependencies are stubbed only by offline tests when absent.
- Native GUI visual inspection and live IPC / PCM install, track insertion, refill and snap behavior remain unverified in KiCad because the build environment lacks KiCad and wxPython. No claim of production readiness.

To run offline geometry/payload tests in the plugins folder:

    python -m unittest discover -s tests -v

To open the native offline dialog (requires installed dependencies and a graphical session):

    python entrypoint.py --demo --demo-layers 4

## Package identity

`com.github.kicad-spiral-winding.generator` (retained from Gemini 1.0.0). Version 1.4.0, testing; not published to the public PCM repository.
