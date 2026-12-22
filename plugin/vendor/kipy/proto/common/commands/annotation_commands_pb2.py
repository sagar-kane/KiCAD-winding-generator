"""Generated protocol buffer code."""
from google.protobuf import descriptor as _descriptor
from google.protobuf import descriptor_pool as _descriptor_pool
from google.protobuf import runtime_version as _runtime_version
from google.protobuf import symbol_database as _symbol_database
from google.protobuf.internal import builder as _builder
_runtime_version.ValidateProtobufRuntimeVersion(_runtime_version.Domain.PUBLIC, 5, 29, 6, '', 'common/commands/annotation_commands.proto')
_sym_db = _symbol_database.Default()
from ...common.types import base_types_pb2 as common_dot_types_dot_base__types__pb2
DESCRIPTOR = _descriptor_pool.Default().AddSerializedFile(b'\n)common/commands/annotation_commands.proto\x12\x15kiapi.common.commands\x1a\x1dcommon/types/base_types.proto"\x8d\x02\n\x19ForwardAnnotationSettings\x12>\n\nmatch_mode\x18\x01 \x01(\x0e2*.kiapi.common.commands.AnnotationMatchMode\x12\x0f\n\x07dry_run\x18\x02 \x01(\x08\x12\x1f\n\x17delete_extra_footprints\x18\x03 \x01(\x08\x12\x19\n\x11update_footprints\x18\x04 \x01(\x08\x12\x17\n\x0ftransfer_groups\x18\x05 \x01(\x08\x12\x16\n\x0eoverride_locks\x18\x06 \x01(\x08\x12\x15\n\rupdate_fields\x18\x07 \x01(\x08\x12\x1b\n\x13remove_extra_fields\x18\x08 \x01(\x08"\xce\x01\n\x18UpdateBoardFromSchematic\x124\n\x05board\x18\x01 \x01(\x0b2%.kiapi.common.types.DocumentSpecifier\x128\n\tschematic\x18\x02 \x01(\x0b2%.kiapi.common.types.DocumentSpecifier\x12B\n\x08settings\x18\x03 \x01(\x0b20.kiapi.common.commands.ForwardAnnotationSettings"\xae\x02\n\x16BackAnnotationSettings\x12\x0f\n\x07dry_run\x18\x01 \x01(\x08\x12\x19\n\x11update_footprints\x18\x02 \x01(\x08\x12\x15\n\rupdate_values\x18\x03 \x01(\x08\x12\x18\n\x10update_net_names\x18\x04 \x01(\x08\x12\x19\n\x11update_attributes\x18\x05 \x01(\x08\x12\x1b\n\x13update_other_fields\x18\x06 \x01(\x08\x12\x19\n\x11prefer_unit_swaps\x18\x07 \x01(\x08\x12\x18\n\x10prefer_pin_swaps\x18\x08 \x01(\x08\x12J\n\x0ereference_mode\x18\t \x01(\x0e22.kiapi.common.commands.BackAnnotationReferenceMode"\xcb\x01\n\x18UpdateSchematicFromBoard\x128\n\tschematic\x18\x01 \x01(\x0b2%.kiapi.common.types.DocumentSpecifier\x124\n\x05board\x18\x02 \x01(\x0b2%.kiapi.common.types.DocumentSpecifier\x12?\n\x08settings\x18\x03 \x01(\x0b2-.kiapi.common.commands.BackAnnotationSettings"t\n\x19ForwardAnnotationResponse\x12\x13\n\x0berror_count\x18\x01 \x01(\r\x12\x15\n\rwarning_count\x18\x02 \x01(\r\x12\x1b\n\x13new_footprint_count\x18\x03 \x01(\r\x12\x0e\n\x06report\x18\x04 \x01(\t"j\n\x16BackAnnotationResponse\x12\x13\n\x0berror_count\x18\x01 \x01(\r\x12\x15\n\rwarning_count\x18\x02 \x01(\r\x12\x14\n\x0cchange_count\x18\x03 \x01(\r\x12\x0e\n\x06report\x18\x04 \x01(\t*G\n\x13AnnotationMatchMode\x12\x0f\n\x0bAMM_UNKNOWN\x10\x00\x12\x0c\n\x08AMM_UUID\x10\x01\x12\x11\n\rAMM_REFERENCE\x10\x02*g\n\x1bBackAnnotationReferenceMode\x12\x10\n\x0cBARM_UNKNOWN\x10\x00\x12\x1a\n\x16BARM_UPDATE_REFERENCES\x10\x01\x12\x1a\n\x16BARM_RELINK_FOOTPRINTS\x10\x02b\x06proto3')
_globals = globals()
_builder.BuildMessageAndEnumDescriptors(DESCRIPTOR, _globals)
_builder.BuildTopDescriptorsAndMessages(DESCRIPTOR, 'common.commands.annotation_commands_pb2', _globals)
if not _descriptor._USE_C_DESCRIPTORS:
    DESCRIPTOR._loaded_options = None
    _globals['_ANNOTATIONMATCHMODE']._serialized_start = 1317
    _globals['_ANNOTATIONMATCHMODE']._serialized_end = 1388
    _globals['_BACKANNOTATIONREFERENCEMODE']._serialized_start = 1390
    _globals['_BACKANNOTATIONREFERENCEMODE']._serialized_end = 1493
    _globals['_FORWARDANNOTATIONSETTINGS']._serialized_start = 100
    _globals['_FORWARDANNOTATIONSETTINGS']._serialized_end = 369
    _globals['_UPDATEBOARDFROMSCHEMATIC']._serialized_start = 372
    _globals['_UPDATEBOARDFROMSCHEMATIC']._serialized_end = 578
    _globals['_BACKANNOTATIONSETTINGS']._serialized_start = 581
    _globals['_BACKANNOTATIONSETTINGS']._serialized_end = 883
    _globals['_UPDATESCHEMATICFROMBOARD']._serialized_start = 886
    _globals['_UPDATESCHEMATICFROMBOARD']._serialized_end = 1089
    _globals['_FORWARDANNOTATIONRESPONSE']._serialized_start = 1091
    _globals['_FORWARDANNOTATIONRESPONSE']._serialized_end = 1207
    _globals['_BACKANNOTATIONRESPONSE']._serialized_start = 1209
    _globals['_BACKANNOTATIONRESPONSE']._serialized_end = 1315