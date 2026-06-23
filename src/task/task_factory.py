from typing import List
from .task import *
from util.device import *
from file_ops.file import *
from file_ops.content_manager import *
from file_ops.content_selector import *
from plugin.plugin import *
from plugin.core_analyzer import *
from plugin.memory_profiler import *
from plugin.image_snapshot import *
from plugin.trace_slice_gfxr import *
from plugin.trace_slice_vktrace import *
from plugin.plugin_manager import *
from pipeline.pipeline_description import *

class TaskFactory:
    def __init__(self, lepus_home : Directory, env_config : JsonFile):
        self._lepus_home = lepus_home
        self._env_config = env_config

    def create(self, last_result : ResultPacket) -> List[Task]:
        pass

class GeneralTaskFactory(TaskFactory):
    def __init__(self, 
                 lepus_home : Directory, 
                 env_config : JsonFile,
                 platform : Platform,
                 plugin_args : Dict, 
                 run_args : str, 
                 env_dict : Dict,
                 execution_mode : str,
                 content_url : str = "",
                 vulkan_app_path : str =""):
        super().__init__(lepus_home, env_config)
        self._platform = platform
        self._plugin_args = plugin_args
        self._plugins = [PluginManager.instance(PluginManager).get_plugin(name) for name in plugin_args.keys() if PluginManager.instance(PluginManager).is_plugin_used(name)]
        self._run_args = run_args
        self._env_dict = env_dict
        self._execution_mode = execution_mode
        self._content_url = content_url
        self._vulkan_app = GenericFile(vulkan_app_path) if vulkan_app_path else None

    def _search_content(self) -> Content:
        content_configs = {
            "standard_list_config" : JsonFile(self._env_config[ConfigKey.STANDARD_CONTENT_LIST_FILE_PATH.value]),
            "custom_list_config" : JsonFile(self._env_config[ConfigKey.CUSTOM_CONTENT_LIST_FILE_PATH.value]),
            "information_config" : JsonFile(self._env_config[ConfigKey.CONTENT_INFORMATION_FILE_PATH.value]),
            "gid_config" : JsonFile(self._env_config[ConfigKey.CONTENT_GIDS_FILE_PATH.value]),
        }
        content_selector = ServiceContentSelector(content_configs, self._content_url)
        content_manager = ContentManager.instance(ContentManager)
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
    
    def _resolve_plugin_args(self):
        if CoreAnalyzer.__name__ in [plugin.get_plugin_name() for plugin in self._plugins] and self._execution_mode != "static_analyzer":
            args_dict = {"target_frames" : self._plugin_args[CoreAnalyzer.__name__]["target_frames"],
                         "config_jq_expr" : {}}
            self._plugin_args[ImageSnapshot.__name__] = args_dict
            image_snapshot_plugin = PluginManager.instance(PluginManager).get_plugin(ImageSnapshot.__name__)
            self._plugins.append(image_snapshot_plugin)

    def create(self, last_result : ResultPacket) -> List[Task]:
        if self._vulkan_app is None and self._content_url is None:
            logger.error(f'[ERROR]Task init error. At least one of Content URL and Vulkan app should be given.')
            exit(1)
        content = self._search_content() if self._content_url else None
        self._resolve_plugin_args()
        run_info_dict = {}
        pipeline_patch = PipelinePatch()
        for plugin in self._plugins:
            if plugin.is_run_independently() and len(self._plugins) > 1:
                logger.error(f'[ERROR]Task init error. Plugin {plugin.get_plugin_name()} should run independently.')
                exit(1)
            args_dict = self._plugin_args[plugin.get_plugin_name()]
            run_info = plugin.create_run_info(args_dict)
            run_info.run_args(self._run_args).app_env_dict(self._env_dict.copy()).config_jq_expressions(args_dict["config_jq_expr"])
            run_info_dict[plugin] = run_info
            dependency_run_info = plugin.create_dependency_run_info(self._plugin_args)
            run_info_dict.update(dependency_run_info)
            patch_options = plugin.create_patch_options(TestType.SERVICE, self._platform, self._execution_mode, True if content else False)
            pipeline_patch.merge(plugin.create_pipeline_patch(run_info, patch_options))
        pipeline_entry_path = self._env_config[ConfigKey.PIPELINE_CONFIG_ENTRY.value]
        pipeline_description = PipelineDescription(pipeline_entry_path, self._platform, self._execution_mode, pipeline_patch, VariablePool())
        if content is not None:
            task = TraceReplayTask(self._lepus_home, self._env_config, self._platform, run_info_dict.copy(), self._plugins, pipeline_description, None, content, execution_mode=self._execution_mode)
        else:
            task = VulkanAppTask(self._lepus_home, self._env_config, self._platform, run_info_dict.copy(), self._plugins, pipeline_description, None, self._vulkan_app, execution_mode=self._execution_mode)
        workspace = self._query_workspace(run_info_dict, content)
        task.dispatch_workspace(workspace)
        return [task]
    
    def _query_workspace(self, run_info_dict : Dict[Plugin, RunInfo], content : Content) -> Directory:
        if content is not None:
            workdir_name = content.content_name
        else:
            workdir_name = self._vulkan_app.get_file_name_without_suffix() if Platform.is_linux_platform(self._platform.value) else self._vulkan_app.absolute_path
        workspace = FileManager.instance(FileManager).dispatch_workspace(run_info_dict, workdir_name)
        return workspace
        
class TestFarmTaskFactory(TaskFactory):
    def __init__(self, 
                 lepus_home : Directory,
                 env_config : JsonFile,
                 tiers : List[int], 
                 plugins : List[Plugin],
                 test_type : TestType,
                 run_rt_contents : bool = True,
                 run_common_contents : bool = True,
                 static_only : bool = False):
        super().__init__(lepus_home, env_config)
        self._tiers = tiers
        self._plugins = plugins
        self._test_type = test_type
        self._run_rt_contents = run_rt_contents
        self._run_common_contents = run_common_contents
        self._static_only = static_only

    def create(self, last_result : ResultPacket) -> List[Task]:
        tasks = []
        test_contents = self._search_contents()
        for content in test_contents:
            # Skip contents that do not have any target frames (custom content without frame_range)
            if not content.target_frames:
                logger.warning(f"[WARNING] Content {content.content_name} has no target_frames; skipping in test farm.")
                continue
            for plugin in self._plugins:
                if "exclude_feature_test" in content.content_information:
                    exclude_features = content.content_information["exclude_feature_test"]
                    if plugin.get_plugin_name() in exclude_features:
                        continue
                if (content.type == FileType.VKTRACE and plugin.get_plugin_name() == TraceSliceGfxr.__name__) or \
                    (content.type == FileType.GFXR and plugin.get_plugin_name() == TraceSliceVktrace.__name__):
                    continue
                # For TraceSlice tasks, gid configs are only valid for the first frame, so skip frame loop
                if plugin.get_plugin_name() == TraceSliceGfxr.__name__ or plugin.get_plugin_name() == TraceSliceVktrace.__name__:
                    target_frame = content.target_frames[0]
                    gid_lists = content.gid_lists if len(content.gid_lists) > 0 else []
                    gid_lists = gid_lists if self._test_type.value == TestType.WEEKLY.value else gid_lists[0:1]
                    for gid_list in gid_lists:
                        plugin_args = self._resolve_plugin_args(plugin, "layer", target_frame, gid_list)
                        task = self._create_task(content, Platform.ANDROID, "layer", plugin_args)
                        tasks.append(task)
                else:
                    target_frames = content.target_frames if self._test_type.value == TestType.WEEKLY.value else content.target_frames[0:1]
                    for target_frame in target_frames:
                        for execution_mode in plugin._execution_mode:
                            plugin_args = self._resolve_plugin_args(plugin, execution_mode, target_frame, {})
                            if execution_mode == "layer":
                                if plugin.get_plugin_name() == CoreAnalyzer.__name__ and self._static_only:
                                    logger.info(f"[INFO] Static-only mode; skipping CoreAnalyzer layer task for {content.content_name} frame {target_frame}.")
                                    continue
                                task = self._create_task(content, Platform.ANDROID, execution_mode, plugin_args)
                            elif execution_mode == "static_analyzer":
                                task = self._create_task(content, Platform.X64, execution_mode, plugin_args)
                            tasks.append(task)
        return tasks

    def _resolve_plugin_args(self, plugin : Plugin, execution_mode : str, target_frame : int, gid_list : Dict[str, int]) -> Dict[str, Dict]:
        plugin_args = {}
        args_dict = {"target_frames" : [target_frame], "config_jq_expr" : {}}
        if plugin.get_plugin_name() == CoreAnalyzer.__name__ or plugin.get_plugin_name() == MemoryProfiler.__name__:
            args_dict["static"] = True if execution_mode == "static_analyzer" else False
        if plugin.get_plugin_name() == CoreAnalyzer.__name__:
            args_dict["resource_footprint"] = self._test_type in [TestType.PRECOMMIT, TestType.WEEKLY]
        if plugin.get_plugin_name() == CoreAnalyzer.__name__ and execution_mode != "static_analyzer":
            plugin_args[ImageSnapshot.__name__] = {"target_frames" : [target_frame], "config_jq_expr" : {}}
        if plugin.get_plugin_name() == TraceSliceGfxr.__name__ or plugin.get_plugin_name() == TraceSliceVktrace.__name__:
            plugin_args[ImageSnapshot.__name__] = {"target_frames" : [1], "config_jq_expr" : {}}
            if (plugin.get_plugin_name() == TraceSliceVktrace.__name__):
                plugin_args[CoreAnalyzer.__name__] = {"target_frames" : [target_frame], "config_jq_expr" : {}}
            args_dict["slice_pass_count"] = 0
            args_dict["slice_pass_start_id"] = 0
            args_dict["cmd_buf_begin_id"] = 0
            args_dict["begin_gid"] = 0
            args_dict["end_gid"] = 0
            slice_keys = ["slice_cmd_buf_begin_id", "slice_pass_start_id", "slice_pass_count", "begin_gid", "end_gid"]
            for key in slice_keys:
                if key in gid_list:
                    normalized_key = "cmd_buf_begin_id" if key == "slice_cmd_buf_begin_id" else key
                    args_dict[normalized_key] = gid_list[key]
            if plugin.get_plugin_name() == TraceSliceVktrace.__name__:
                args_dict["config_jq_expr"]["$.begin_gid"] = args_dict["begin_gid"]
                args_dict["config_jq_expr"]["$.end_gid"] = args_dict["end_gid"]
            else:
                args_dict["config_jq_expr"]["$.slice_cmd_buf_begin_id"] = args_dict["cmd_buf_begin_id"]
                args_dict["config_jq_expr"]["$.slice_pass_start_id"] = args_dict["slice_pass_start_id"]
                args_dict["config_jq_expr"]["$.slice_pass_count"] = args_dict["slice_pass_count"]
        plugin_args[plugin.get_plugin_name()] = args_dict
        return plugin_args
    
    def _create_task(self, content : Content, platform : Platform, execution_mode : str, plugin_args : Dict):
        run_info_dict = {}
        pipeline_patch = PipelinePatch()
        plugins = []

        is_trace_slice_task = (TraceSliceGfxr.__name__ in plugin_args) or (TraceSliceVktrace.__name__ in plugin_args)
        # Only TraceSlice tasks should verify golden images in test farm runs.
        skip_golden_verify = (CoreAnalyzer.__name__ in plugin_args) and (not is_trace_slice_task)
        for plugin_name in plugin_args.keys():
            plugin = PluginManager.instance(PluginManager).get_plugin(plugin_name)
            plugins.append(plugin)
            args_dict = plugin_args[plugin_name]
            run_info = plugin.create_run_info(args_dict)
            run_info.run_args("").app_env_dict({}).config_jq_expressions(args_dict.get("config_jq_expr", {}))
            run_info_dict[plugin] = run_info
            dependency_run_info = plugin.create_dependency_run_info(plugin_args)
            run_info_dict.update(dependency_run_info)

            patch_options = plugin.create_patch_options(self._test_type, platform, execution_mode, True)
            if plugin_name == ImageSnapshot.__name__ and skip_golden_verify:
                # Prefer explicit policy over overloading test_type.
                if hasattr(patch_options, "verify_golden_image"):
                    patch_options.verify_golden_image = False
            pipeline_patch.merge(plugin.create_pipeline_patch(run_info, patch_options))
        pipeline_entry_path = self._env_config[ConfigKey.PIPELINE_CONFIG_ENTRY.value]
        pipeline_description = PipelineDescription(pipeline_entry_path, platform, execution_mode, pipeline_patch, VariablePool())
        task = TraceReplayTask(self._lepus_home, self._env_config, platform, run_info_dict.copy(), plugins, pipeline_description, None, content, execution_mode=execution_mode)
        task.dispatch_workspace(self._query_workspace(run_info_dict, content))
        return task
    
    def _search_contents(self) -> List[Content]:
        content_configs = {
            "standard_list_config" : JsonFile(self._env_config[ConfigKey.STANDARD_CONTENT_LIST_FILE_PATH.value]),
            "custom_list_config" : JsonFile(self._env_config[ConfigKey.CUSTOM_CONTENT_LIST_FILE_PATH.value]),
            "information_config" : JsonFile(self._env_config[ConfigKey.CONTENT_INFORMATION_FILE_PATH.value]),
            "gid_config" : JsonFile(self._env_config[ConfigKey.CONTENT_GIDS_FILE_PATH.value]),
        }
        content_selector = PrecommitContentSelector(content_configs) if self._test_type.value == TestType.PRECOMMIT.value else WeeklyContentSelector(content_configs, self._run_rt_contents, self._run_common_contents)
        content_manager = ContentManager.instance(ContentManager)
        content_manager.generate_content_list(content_selector)
        logger.info(f'[INFO] Load content finish. Total count : {len(content_manager.content_list)}.')
        test_contents = []
        for tier in self._tiers:
            test_contents.extend(content_manager.get_tier_contents(tier))
        return test_contents
        
    def _query_workspace(self, run_info_dict : Dict[Plugin, RunInfo], content : Content) -> Directory:
        workspace = FileManager.instance(FileManager).dispatch_workspace(run_info_dict, content.content_name)
        return workspace
