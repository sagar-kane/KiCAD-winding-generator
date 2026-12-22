# Third-party notices

## python-planar-magnetics

Source: Donny Zimmanck / dzimmanck, python-planar-magnetics, `planar_magnetics/windings/spirals.py` and `planar_magnetics/utils.py`.
Repository: https://github.com/dzimmanck/python-planar-magnetics (main branch, source reviewed December 22, 2026).
License: Apache License, Version 2.0; see `licenses/Apache-2.0.txt`.

The geometric progression of annular turn radii is adapted into a continuous variable-width radial profile in `spiral_generator/geometry.py`. The nominal copper weight conversion (35 micrometers per oz) is also used. Version 1.4.0 additionally implements the upstream concentric arc boundaries and implicit straight connectors in `spiral_generator/repository_outline.py` (unsmoothed radius=0 variant), with the same inner/outer radii and annulus resistance formula. The original exporter and smoothing code are not bundled: arcs are tessellated for editable KiCad zone polygons, and the original geometry is translated, rotated or mirrored for PCB coordinates. The adapted implementation modifies the turn count budget, clamps the minimum width, fits the outer diameter with bisection and uses the existing plugin clearance recurrence and shape constructors. No upstream endorsement is implied.

## kicad-python

The existing bundled IPC wrapper remains under its MIT license: `vendor/kipy/LICENSE`.
