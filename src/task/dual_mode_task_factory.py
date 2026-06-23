import copy
from typing import Dict, List

from task.task import Task
from task.task_factory import GeneralTaskFactory, TaskFactory
from task.task import Platform
from util.device import ResultPacket
from file_ops.file import Directory, JsonFile


class DualModeTaskFactory(TaskFactory):
    """Creates two tasks — one static_analyzer (x64) and one layer — from a
    single factory configuration.

    The static task always runs on Platform.X64 regardless of ``layer_platform``.
    The layer task runs on ``layer_platform`` (android / arm64 / x64).

    ImageSnapshot injection for the layer task is handled automatically by
    ``GeneralTaskFactory._resolve_plugin_args()`` because it checks
    ``execution_mode != "static_analyzer"``.

    Usage::

        factory = DualModeTaskFactory(
            layer_platform=Platform.ANDROID,
            lepus_home=..., env_config=...,
            plugin_args={"CoreAnalyzer": {...}},
            run_args="", env_dict={}, content_url="https://..."
        )
        tasks = factory.create(last_result=None)  # returns [static_task, layer_task]
    """

    def __init__(
        self,
        layer_platform: Platform,
        lepus_home: Directory,
        env_config: JsonFile,
        plugin_args: Dict,
        run_args: str,
        env_dict: Dict,
        content_url: str = "",
        vulkan_app_path: str = "",
    ):
        super().__init__(lepus_home, env_config)

        # Deep-copy plugin_args for each factory independently
        static_plugin_args = copy.deepcopy(plugin_args)
        layer_plugin_args = copy.deepcopy(plugin_args)

        # The workspace suffix (e.g. +CoreAnalyzer_static vs +CoreAnalyzer_layer) is
        # driven by RunInfo.get_static().  That flag is populated from
        # plugin_args[name]["static"], which ServiceArgumentParser sets from
        # args["static"] — False when --merged is used.  Force it to True for
        # every plugin in the static factory so the directory suffix is correct.
        for name in static_plugin_args:
            static_plugin_args[name]["static"] = True

        common_base = dict(
            lepus_home=lepus_home,
            env_config=env_config,
            run_args=run_args,
            env_dict=env_dict,
            content_url=content_url,
            vulkan_app_path=vulkan_app_path,
        )
        self._static_factory = GeneralTaskFactory(
            **common_base,
            plugin_args=static_plugin_args,
            platform=Platform.X64,
            execution_mode="static_analyzer",
        )
        self._layer_factory = GeneralTaskFactory(
            **common_base,
            plugin_args=layer_plugin_args,
            platform=layer_platform,
            execution_mode="layer",
        )

    def create(self, last_result: ResultPacket) -> List[Task]:
        static_tasks = self._static_factory.create(last_result)
        layer_tasks = self._layer_factory.create(last_result)
        return static_tasks + layer_tasks
