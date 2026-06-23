from typing import List, Dict
from util.constants import *

# Automatically generate getter and setter methods based on the properties defined in the subclass.
class DataInfo():
    def __init_subclass__(cls):
        for attr in cls.__annotations__:
            def getter(self, attr=attr):
                return getattr(self, f"_{attr}")

            def setter(self, value, attr=attr):
                setattr(self, f"_{attr}", value)
                return self
            
            if not hasattr(cls, f"get_{attr}"):
                setattr(cls, f"get_{attr}", getter)
            if not hasattr(cls, f"{attr}"):
                setattr(cls, f"{attr}", setter)

    def __init__(self, **kwargs):
        for key in self.__annotations__:
            setattr(self, f"_{key}", kwargs.get(key, None))

class PluginInfo(DataInfo):
    plugin_name : str
    config_jq_expressions : List[str]
    manifest_file_name : str
    config_file_name : str
    run_args : str

class ImageSnapshotInfo(PluginInfo):
    target_frames : List[int]

class CoreAnalyzerInfo(PluginInfo):
    target_frames : List[int] 
    static : bool
    resource_footprint: bool
    command_dependency_chain: bool

class MemoryProfilerInfo(PluginInfo):
    static : bool

class TraceSliceInfo(PluginInfo):
    target_frame : int
    pass_id : int
    pass_count : int

class TraceSliceGFXRInfo(TraceSliceInfo):
    cmd_buf_begin_id : int
    slice_pass_start_id : int
    slice_param_list : List[int]

class TraceSliceVktraceInfo(TraceSliceInfo):
    begin_gid : int
    end_gid : int
    gid_pair : List[int]

class TaskArgsInfo(DataInfo):
    plugin_info_dict : Dict[str, PluginInfo]
    app_env_dict : Dict[str, str]
