import os
from typing import Dict
from collections import defaultdict
from util.constants import *
from pipeline.pipeline_mainline import *
from file_ops.file import *
from file_ops.content import *
from dataclasses import dataclass

class StageOperationType(Enum):
    PREPEND = 0
    REMOVE = 1
    REPLACE = 2
    APPEND = 3

    @staticmethod
    def to_string(operation_type):
        if isinstance(operation_type, StageOperationType):
            return operation_type.name
        raise ValueError("Invalid StageOperationType")

class VariablePool:
    def __init__(self):
        self.variable_pool = {}

    def generate_variable(self, workspace : Directory, remote_workspace : Directory, lepus_home : Directory, platform : Platform, content : Content, vulkan_app_path : str):
        self.variable_pool["workspace"] = workspace.absolute_path
        self.variable_pool["remote_workspace"] = remote_workspace.absolute_path if remote_workspace else ""
        self.variable_pool["lepus_home"] = lepus_home.absolute_path
        self.variable_pool["platform"] = platform.value
        self.variable_pool["vulkan_app_path"] = vulkan_app_path
        self.variable_pool["content_name"] = content.content_name if content else ""
        self.variable_pool["content_type"] = content.type.value if content else FileType.UNKNOWN.value

class PipelinePatchItem:
    def __init__(self, mainline_id : MainlineId, operation : StageOperationType, stage_cls : str = None, stage_attribute : Dict = {}, priority : int = 0):
        self.mainline_id = mainline_id
        self.operation = operation
        self.stage_cls = stage_cls
        self.stage_attribute = stage_attribute
        self.priority = priority

class PipelinePatch:
    def __init__(self):
        self._patch_list = []

    def get_patch_items(self, mainline_id : MainlineId, operation : StageOperationType = None) -> List[PipelinePatchItem]:
        if operation:
            return [item for item in self._patch_list if item.mainline_id == mainline_id and item.operation == operation]
        return [item for item in self._patch_list if item.mainline_id == mainline_id]

    def valid(self):
        id_group = defaultdict(list)
        for item in self._patch_list:
            id_group[item.mainline_id].append(item)
        result = []
        for mainline_id, items in id_group.items():
            operations = set(item.operation for item in items)
            if StageOperationType.REPLACE in operations and StageOperationType.REMOVE in operations:
                filtered = [item for item in items if item.operation != StageOperationType.REMOVE]
            else:
                filtered = items
            result.extend(filtered)
        self._patch_list = result

    def sort(self):
        self._patch_list.sort(key=lambda item : (item.mainline_id.value, item.operation.value, item.priority))

    def insert(self, patch_item : PipelinePatchItem):
        self._patch_list.append(patch_item)
        self.valid()
        self.sort()
    
    def merge(self, pipeline_patch):
        combined = self._patch_list + pipeline_patch._patch_list
        result = []
        id_group = defaultdict(list)
        for item in combined:
            id_group[item.mainline_id.value].append(item)
        for mainline_id, location_items in id_group.items():
            operation_groups = defaultdict(list)
            for item in location_items:
                operation_groups[item.operation].append(item)
            if StageOperationType.REMOVE in operation_groups.keys() and StageOperationType.REPLACE in operation_groups.keys():
                del operation_groups[StageOperationType.REMOVE]
            for operation_type, operation_items in operation_groups.items():
                if operation_type == StageOperationType.REPLACE:
                    max_priority = max(item.priority for item in operation_items)
                    max_items = [item for item in operation_items if item.priority == max_priority]
                    result.extend(max_items)
                else:
                    result.extend(operation_items)
        self._patch_list = result
        self.valid()
        self.sort()
    
    def print(self):
        logger.debug("[DEBUG] Patch List:")
        for item in self._patch_list:
            logger.debug(f"[DEBUG] Mainline ID: {item.mainline_id}, StageClass: {item.stage_cls}, Operation: {StageOperationType.to_string(item.operation)}, Priority: {item.priority}")

@dataclass
class PatchOptions:
    test_type : TestType
    platform : Platform
    execution_mode : str    # layer or static_analyzer
    is_retrace : bool

class PipelineDescription:
    def __init__(self, 
                 pipeline_entry_path : str, 
                 platform : Platform, 
                 execution_mode : str,
                 pipeline_patch : PipelinePatch = None,
                 variable_pool : VariablePool = None):
        self._pipeline_entry_path = pipeline_entry_path
        self.pipeline_config_path = self.get_pipeline_config_path(platform, execution_mode)
        self.pipeline_patch = pipeline_patch
        self.variable_pool = variable_pool

    def get_pipeline_config_path(self, platform : Platform, execution_mode : str):
        mode = "static" if execution_mode == "static_analyzer" else execution_mode
        pipeline_config_name = f"pipeline_general_{mode}_{platform.value}.json"
        return os.path.join(self._pipeline_entry_path, pipeline_config_name)
