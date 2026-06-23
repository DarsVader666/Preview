from typing import List, Dict
from file_ops.file import *
from plugin.plugin_manager import *
from plugin.core_analyzer import *
from .task import *
from .task_factory import *

class TraceSliceTaskFactory(TaskFactory):
    def __init__(self,
                 lepus_home : Directory, 
                 env_config : JsonFile,
                 platform : Platform,
                 plugin_args : Dict,
                 run_args : str, 
                 env_dict : Dict,
                 execution_mode : str,
                 content_url : str):
        super().__init__(lepus_home, env_config)
        self._platform = platform
        self._plugin = PluginManager.instance(PluginManager).get_plugin(list(plugin_args.keys())[0])
        self._plugin_args = plugin_args
        if not self._valid_plugin():
            logger.error("[ERROR] Trace Slice task factory only support for trace slice plugin.")
            exit(1)
        self._run_args = run_args
        self._env_dict = env_dict
        self._execution_mode = execution_mode
        self._content_url = content_url

    def _search_content(self) -> Content:
        content_configs = {
            "standard_list_config" : JsonFile(self._env_config[ConfigKey.STANDARD_CONTENT_LIST_FILE_PATH.value]),
            "custom_list_config" : JsonFile(self._env_config[ConfigKey.CUSTOM_CONTENT_LIST_FILE_PATH.value]),
            "information_config" : JsonFile(self._env_config[ConfigKey.CONTENT_INFORMATION_FILE_PATH.value]),
            "gid_config" : JsonFile(self._env_config[ConfigKey.CONTENT_GIDS_FILE_PATH.value]),
        }
        content_selector = ServiceContentSelector(content_configs, self._content_url)
        content_manager = ContentManager(self._env_config, content_configs)
        content_manager.generate_content_list(content_selector)
        if not len(content_manager.content_list.values()) == 1:
            if len(content_manager.content_list) < 1:
                logger.error(f"[ERROR] No content has been loaded. Please check the custom content file and entry args --content-url.")
            else:
                logger.error(f"[ERROR] More than one content has been loaded.")
            logger.error(f"[ERROR] Content list length {len(content_manager.content_list)}.")
            exit(1)
        content = list(content_manager.content_list.values())[0]
        return content

    def _valid_plugin(self) -> bool:
        if len(self._plugin_args.keys()) != 1:
            return False
        plugin_name = list(self._plugin_args.keys())[0]
        return plugin_name == TraceSliceGfxr.__name__ or plugin_name == TraceSliceVktrace.__name__
    
    def create(self, last_result) -> List[Task]:
        content = self._search_content()
        return SingleSliceTaskFactory(
            self._lepus_home, self._env_config, self._platform, self._plugin,
            self._plugin_args.copy(), self._run_args, self._env_dict, self._execution_mode,
            content
        ).create(None)
    
class SingleSliceTaskFactory(TaskFactory):
    def __init__(self,
                 lepus_home : Directory, 
                 env_config : JsonFile,
                 platform : Platform,
                 plugin : ParameterizedPlugin,
                 plugin_args : Dict,
                 run_args : str, 
                 env_dict : Dict,
                 execution_mode : str,
                 content : Content):
        super().__init__(lepus_home, env_config)
        self._platform = platform
        self._plugin = plugin
        self._plugin_args = plugin_args
        if not self._valid_plugin():
            logger.error("[ERROR] Single slice task factory only support for plugin trace_slice_gfxr or trace_slice_vktrace.")
            exit(1)
        self._run_args = run_args
        self._env_dict = env_dict
        self._execution_mode = execution_mode
        self._content = content

    def _valid_plugin(self) -> bool:
        return self._plugin.get_plugin_name() == TraceSliceGfxr.__name__ or self._plugin.get_plugin_name() == TraceSliceVktrace.__name__
    
    def _resolve_plugin_args(self):
        target_frames = self._plugin_args[self._plugin.get_plugin_name()].get("target_frames", [1])
        self._plugin_args[ImageSnapshot.__name__] = {"target_frames" : target_frames, "config_jq_expr" : {}}
        if self._plugin.get_plugin_name() == TraceSliceVktrace.__name__:
            # TraceSliceVktrace depends on CoreAnalyzer at runtime.
            self._plugin_args[CoreAnalyzer.__name__] = {
                "target_frames": target_frames,
                "command_dependency_chain": True,
                "resource_footprint": False,
                "static": False,
                "config_jq_expr": {}
            }
    
    def create(self, last_result : ResultPacket) -> List[Task]:
        self._resolve_plugin_args()
        run_info_dict = {}
        plugins = []
        for plugin_name in self._plugin_args.keys():
            plugin = PluginManager.instance(PluginManager).get_plugin(plugin_name)
            plugins.append(plugin)
            run_info = plugin.create_run_info(self._plugin_args[plugin_name]).config_jq_expressions(self._plugin_args[plugin_name].get("config_jq_expr", {})).app_env_dict(self._env_dict).run_args(self._run_args)
            run_info_dict[plugin] = run_info
            dependency_run_info = plugin.create_dependency_run_info(self._plugin_args)
            run_info_dict.update(dependency_run_info)
        pipeline_entry_path = self._env_config[ConfigKey.PIPELINE_CONFIG_ENTRY.value]
        trace_slice_run_info = run_info_dict[self._plugin]
        pipeline_patch = self._plugin.create_pipeline_patch(trace_slice_run_info, self._plugin.create_patch_options(TestType.SERVICE, self._platform, self._execution_mode, True))
        pipeline_description = PipelineDescription(pipeline_entry_path, self._platform, self._execution_mode, pipeline_patch, VariablePool())
        task = TraceReplayTask(self._lepus_home, self._env_config, self._platform, run_info_dict.copy(), plugins, pipeline_description, None, self._content, execution_mode=self._execution_mode)
        workspace_naming = {self._plugin : trace_slice_run_info}
        workspace = FileManager.instance(FileManager).dispatch_workspace(workspace_naming, self._content.content_name)
        task.dispatch_workspace(workspace)
        return [task]
