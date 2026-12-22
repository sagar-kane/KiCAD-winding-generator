"""UI state logic for synchronizing layers, total turns, turns per layer, and custom per-layer turns.

Separated from Tkinter widgets so every interaction can be unit-tested headlessly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .models import CopperLayerInfo, LayerWindingSpec


class LayerSourceMode(str, Enum):
    """How the active layer count and copper layers are populated."""

    AUTO_BOARD_SETUP = "auto_board_setup"
    AUTO_VISIBLE_LAYERS = "auto_visible_layers"
    MANUAL = "manual"

    @property
    def label(self) -> str:
        return {
            LayerSourceMode.AUTO_BOARD_SETUP: "Auto: Board Setup copper layers",
            LayerSourceMode.AUTO_VISIBLE_LAYERS: "Auto: Visible copper layers in Editor",
            LayerSourceMode.MANUAL: "Manual",
        }[self]


@dataclass
class LayerRowState:
    """Editable state for one layer row in the generator dialog."""

    layer_id: int
    layer_name: str
    turns: float


@dataclass
class LayerTurnState:
    """Coordinates layer auto-population and uniform vs. custom per-layer turns."""

    enabled_copper_layers: list[CopperLayerInfo]
    visible_copper_layers: list[CopperLayerInfo]
    source_mode: LayerSourceMode = LayerSourceMode.AUTO_BOARD_SETUP
    custom_per_layer: bool = False
    layer_count: int = 2
    turns_per_layer: float = 4.0
    total_turns: float = 8.0
    last_uniform_driver: str = "turns_per_layer"  # or "total_turns"
    rows: list[LayerRowState] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.enabled_copper_layers:
            raise ValueError("enabled_copper_layers cannot be empty.")
        if not self.visible_copper_layers:
            self.visible_copper_layers = list(self.enabled_copper_layers)
        self.apply_source_mode(self.source_mode)

    @property
    def max_layers(self) -> int:
        return len(self.enabled_copper_layers)

    def _select_layers_for_count(
        self, count: int, pool: list[CopperLayerInfo]
    ) -> list[CopperLayerInfo]:
        clamped = max(1, min(count, len(pool)))
        return pool[:clamped]

    def _rebuild_rows(
        self, selected_layers: list[CopperLayerInfo], preserve_custom: bool = True
    ) -> None:
        old_turns_by_id = {row.layer_id: row.turns for row in self.rows}
        old_turns_by_idx = [row.turns for row in self.rows]

        new_rows: list[LayerRowState] = []
        for idx, info in enumerate(selected_layers):
            if self.custom_per_layer and preserve_custom:
                if info.layer_id in old_turns_by_id:
                    turns = old_turns_by_id[info.layer_id]
                elif idx < len(old_turns_by_idx):
                    turns = old_turns_by_idx[idx]
                else:
                    turns = self.turns_per_layer
            else:
                turns = self.turns_per_layer
            new_rows.append(
                LayerRowState(
                    layer_id=info.layer_id,
                    layer_name=info.canonical_name,
                    turns=round(turns, 4),
                )
            )

        self.rows = new_rows
        self.layer_count = len(new_rows)
        self._sync_totals_after_layer_change()

    def _sync_totals_after_layer_change(self) -> None:
        if self.custom_per_layer:
            self.total_turns = round(sum(r.turns for r in self.rows), 4)
            self.turns_per_layer = round(
                self.total_turns / max(1, self.layer_count), 4
            )
            return

        if self.last_uniform_driver == "total_turns":
            self.turns_per_layer = round(
                self.total_turns / max(1, self.layer_count), 4
            )
        else:
            self.total_turns = round(self.turns_per_layer * self.layer_count, 4)

        for row in self.rows:
            row.turns = self.turns_per_layer

    def apply_source_mode(self, mode: LayerSourceMode) -> None:
        """Switch layer auto-population mode and update active rows."""
        self.source_mode = mode
        if mode == LayerSourceMode.AUTO_BOARD_SETUP:
            selected = list(self.enabled_copper_layers)
        elif mode == LayerSourceMode.AUTO_VISIBLE_LAYERS:
            selected = list(self.visible_copper_layers)
        else:
            selected = self._select_layers_for_count(
                self.layer_count, self.enabled_copper_layers
            )
        self._rebuild_rows(selected, preserve_custom=True)

    def set_manual_layer_count(self, count: int) -> None:
        """Set layer count manually (switches to Manual mode if needed)."""
        self.source_mode = LayerSourceMode.MANUAL
        selected = self._select_layers_for_count(count, self.enabled_copper_layers)
        self._rebuild_rows(selected, preserve_custom=True)

    def set_turns_per_layer(self, turns_per_layer: float) -> None:
        """Update turns per layer in uniform mode and recompute total turns."""
        if turns_per_layer < 0:
            raise ValueError("Turns per layer cannot be negative.")
        self.custom_per_layer = False
        self.last_uniform_driver = "turns_per_layer"
        self.turns_per_layer = round(float(turns_per_layer), 4)
        self.total_turns = round(self.turns_per_layer * self.layer_count, 4)
        for row in self.rows:
            row.turns = self.turns_per_layer

    def set_total_turns(self, total_turns: float) -> None:
        """Update total turns and distribute evenly across active layers."""
        if total_turns < 0:
            raise ValueError("Total turns cannot be negative.")
        self.last_uniform_driver = "total_turns"
        self.total_turns = round(float(total_turns), 4)
        self.turns_per_layer = round(
            self.total_turns / max(1, self.layer_count), 4
        )
        for row in self.rows:
            row.turns = self.turns_per_layer

    def set_custom_per_layer(self, enabled: bool) -> None:
        """Toggle between uniform turns/layer and individual per-layer turns."""
        self.custom_per_layer = bool(enabled)
        if self.custom_per_layer:
            self.total_turns = round(sum(r.turns for r in self.rows), 4)
            self.turns_per_layer = round(
                self.total_turns / max(1, self.layer_count), 4
            )
        else:
            # Collapse back to uniform average turns per layer
            self.turns_per_layer = round(
                self.total_turns / max(1, self.layer_count), 4
            )
            for row in self.rows:
                row.turns = self.turns_per_layer

    def set_layer_turns(self, row_index: int, turns: float) -> None:
        """Set custom turns for a specific layer row and recompute total turns."""
        if turns < 0:
            raise ValueError("Layer turns cannot be negative.")
        self.custom_per_layer = True
        self.rows[row_index].turns = round(float(turns), 4)
        self.total_turns = round(sum(r.turns for r in self.rows), 4)
        self.turns_per_layer = round(
            self.total_turns / max(1, self.layer_count), 4
        )

    def set_row_copper_layer(self, row_index: int, layer_info: CopperLayerInfo) -> None:
        """Assign a specific physical copper layer to a row."""
        self.rows[row_index].layer_id = layer_info.layer_id
        self.rows[row_index].layer_name = layer_info.canonical_name

    def distribute_total_evenly(self) -> None:
        """Distribute current total turns equally across all rows."""
        avg = round(self.total_turns / max(1, self.layer_count), 4)
        for row in self.rows:
            row.turns = avg
        self.turns_per_layer = avg
        self.total_turns = round(sum(r.turns for r in self.rows), 4)

    def copy_first_layer_to_all(self) -> None:
        """Copy Layer 1's turn count to all other active layers."""
        if not self.rows:
            return
        first = self.rows[0].turns
        for row in self.rows:
            row.turns = first
        self.turns_per_layer = first
        self.total_turns = round(sum(r.turns for r in self.rows), 4)

    def to_layer_specs(self) -> list[LayerWindingSpec]:
        """Convert current row states to LayerWindingSpec objects for geometry generation."""
        return [
            LayerWindingSpec(
                layer_id=row.layer_id,
                layer_name=row.layer_name,
                turns=row.turns,
            )
            for row in self.rows
        ]
