from typing import List, Dict
from file_ops.file import *
from plugin.trace_slice_gfxr import *
from .task_factory import *
from .trace_slice_task_factory import *
from .dual_mode_task_factory import DualModeTaskFactory

class TaskFactoryManager:
    def __init__(self, lepus_home : Directory, env_config : JsonFile):
        self._lepus_home = lepus_home
        self._env_config = env_config

    def create_service_factory(self, platform : Platform, plugin_args : Dict, run_args : str, env_dict : Dict, execution_mode : str, content_url : str, vulkan_app_path : str = "") -> TaskFactory:
        if execution_mode == "merged":
            task_factory = DualModeTaskFactory(
                layer_platform=platform,
                lepus_home=self._lepus_home,
                env_config=self._env_config,
                plugin_args=plugin_args,
                run_args=run_args,
                env_dict=env_dict,
                content_url=content_url,
            )
        elif TraceSliceGfxr.__name__ in plugin_args.keys() or TraceSliceVktrace.__name__ in plugin_args.keys():
            task_factory = TraceSliceTaskFactory(self._lepus_home, self._env_config, platform, plugin_args, run_args, env_dict, execution_mode, content_url)
        else:
            task_factory = GeneralTaskFactory(self._lepus_home, self._env_config, platform, plugin_args, run_args, env_dict, execution_mode, content_url, vulkan_app_path)
        return task_factory

    def create_test_farm_factory(self, tiers : List[int], plugins : List[Plugin], test_type : TestType, run_rt_contents : bool = True, run_common_contents : bool = True, static_only : bool = False):
        return TestFarmTaskFactory(self._lepus_home, self._env_config, tiers, plugins, test_type, run_rt_contents, run_common_contents, static_only)

