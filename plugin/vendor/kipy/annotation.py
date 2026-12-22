# Copyright The KiCad Developers
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the “Software”), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Settings for forward and back annotation between a schematic and its board"""

from __future__ import annotations

from kipy.proto.common.commands import annotation_commands_pb2

# Re-exported protobuf enum types
from kipy.proto.common.commands.annotation_commands_pb2 import (  # noqa
    AnnotationMatchMode,
    BackAnnotationReferenceMode,
)
from kipy.wrapper import Wrapper


class ForwardAnnotationSettings(Wrapper):
    """Options for updating a board from its schematic.

    All options start disabled, matching the protocol buffer defaults.  The update itself
    always runs; the options select which extra changes are applied.  Pass an instance to
    :meth:`kipy.KiCad.update_board_from_schematic`.

    .. versionadded:: 0.10.0 (KiCad 11.0)
    """

    def __init__(
        self,
        proto: annotation_commands_pb2.ForwardAnnotationSettings | None = None,
        proto_ref: annotation_commands_pb2.ForwardAnnotationSettings | None = None,
    ):
        self._proto = (
            proto_ref
            if proto_ref is not None
            else annotation_commands_pb2.ForwardAnnotationSettings()
        )

        if proto is not None:
            self._proto.CopyFrom(proto)

    @property
    def match_mode(self) -> annotation_commands_pb2.AnnotationMatchMode.ValueType:
        """How symbols are matched to footprints: by UUID (``AMM_UNKNOWN`` and ``AMM_UUID``
        behave the same) or by reference designator (``AMM_REFERENCE``)"""
        return self._proto.match_mode

    @match_mode.setter
    def match_mode(self, mode: annotation_commands_pb2.AnnotationMatchMode.ValueType):
        self._proto.match_mode = mode

    @property
    def dry_run(self) -> bool:
        """If True, report the changes without applying them"""
        return self._proto.dry_run

    @dry_run.setter
    def dry_run(self, value: bool):
        self._proto.dry_run = value

    @property
    def delete_extra_footprints(self) -> bool:
        """If True, delete footprints that have no matching symbol"""
        return self._proto.delete_extra_footprints

    @delete_extra_footprints.setter
    def delete_extra_footprints(self, value: bool):
        self._proto.delete_extra_footprints = value

    @property
    def update_footprints(self) -> bool:
        """If True, replace footprints with the footprints assigned in the schematic"""
        return self._proto.update_footprints

    @update_footprints.setter
    def update_footprints(self, value: bool):
        self._proto.update_footprints = value

    @property
    def transfer_groups(self) -> bool:
        """If True, transfer group membership from the schematic to the board"""
        return self._proto.transfer_groups

    @transfer_groups.setter
    def transfer_groups(self, value: bool):
        self._proto.transfer_groups = value

    @property
    def override_locks(self) -> bool:
        """If True, allow locked footprints to be changed"""
        return self._proto.override_locks

    @override_locks.setter
    def override_locks(self, value: bool):
        self._proto.override_locks = value

    @property
    def update_fields(self) -> bool:
        """If True, update footprint fields from the corresponding symbol fields"""
        return self._proto.update_fields

    @update_fields.setter
    def update_fields(self, value: bool):
        self._proto.update_fields = value

    @property
    def remove_extra_fields(self) -> bool:
        """If True, remove footprint fields that are not present on the symbol"""
        return self._proto.remove_extra_fields

    @remove_extra_fields.setter
    def remove_extra_fields(self, value: bool):
        self._proto.remove_extra_fields = value


class BackAnnotationSettings(Wrapper):
    """Options for updating a schematic from its board.

    All options start disabled, matching the protocol buffer defaults, and at least one of
    the update options must be enabled or the update is rejected.  Pass an instance to
    :meth:`kipy.KiCad.update_schematic_from_board`.

    .. versionadded:: 0.10.0 (KiCad 11.0)
    """

    def __init__(
        self,
        proto: annotation_commands_pb2.BackAnnotationSettings | None = None,
        proto_ref: annotation_commands_pb2.BackAnnotationSettings | None = None,
    ):
        self._proto = (
            proto_ref
            if proto_ref is not None
            else annotation_commands_pb2.BackAnnotationSettings()
        )

        if proto is not None:
            self._proto.CopyFrom(proto)

    @property
    def reference_mode(self) -> annotation_commands_pb2.BackAnnotationReferenceMode.ValueType:
        """Whether to update symbol references (``BARM_UPDATE_REFERENCES``) or re-link
        footprints to symbols (``BARM_RELINK_FOOTPRINTS``)"""
        return self._proto.reference_mode

    @reference_mode.setter
    def reference_mode(self, mode: annotation_commands_pb2.BackAnnotationReferenceMode.ValueType):
        self._proto.reference_mode = mode

    @property
    def dry_run(self) -> bool:
        """If True, report the changes without applying them"""
        return self._proto.dry_run

    @dry_run.setter
    def dry_run(self, value: bool):
        self._proto.dry_run = value

    @property
    def update_footprints(self) -> bool:
        """If True, update the footprint assigned to each symbol"""
        return self._proto.update_footprints

    @update_footprints.setter
    def update_footprints(self, value: bool):
        self._proto.update_footprints = value

    @property
    def update_values(self) -> bool:
        """If True, update symbol values"""
        return self._proto.update_values

    @update_values.setter
    def update_values(self, value: bool):
        self._proto.update_values = value

    @property
    def update_net_names(self) -> bool:
        """If True, update net names"""
        return self._proto.update_net_names

    @update_net_names.setter
    def update_net_names(self, value: bool):
        self._proto.update_net_names = value

    @property
    def update_attributes(self) -> bool:
        """If True, update symbol attributes"""
        return self._proto.update_attributes

    @update_attributes.setter
    def update_attributes(self, value: bool):
        self._proto.update_attributes = value

    @property
    def update_other_fields(self) -> bool:
        """If True, update symbol fields other than the value and footprint"""
        return self._proto.update_other_fields

    @update_other_fields.setter
    def update_other_fields(self, value: bool):
        self._proto.update_other_fields = value

    @property
    def prefer_unit_swaps(self) -> bool:
        """If True, prefer swapping units to re-linking symbols"""
        return self._proto.prefer_unit_swaps

    @prefer_unit_swaps.setter
    def prefer_unit_swaps(self, value: bool):
        self._proto.prefer_unit_swaps = value

    @property
    def prefer_pin_swaps(self) -> bool:
        """If True, prefer swapping pins to re-linking symbols"""
        return self._proto.prefer_pin_swaps

    @prefer_pin_swaps.setter
    def prefer_pin_swaps(self, value: bool):
        self._proto.prefer_pin_swaps = value
