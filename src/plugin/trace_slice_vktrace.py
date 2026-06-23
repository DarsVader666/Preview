import json
from plugin.plugin import *
from plugin.run_info import *
from plugin.core_analyzer import *
from plugin.image_snapshot import *
from plugin.plugin_manager import *
from pipeline.pipeline_mainline import *

class TraceSliceVktraceInfo(RunInfo):
    target_frame : int
    begin_gid : int
    end_gid : int

class TraceSliceVktraceFilePattern(Enum):
    SLICE_FILES = FilePattern("*.vktrace")
    LOGS = FilePattern("trace_slice.log")
    CONFIGS = FilePattern("*config_trace_slice_vktrace*.json", "configs")
    SNAPSHOTS = FilePattern("*.ppm")

class TraceSliceVktraceHugoFilePattern(Enum):
    SLICE_FILES_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "*.vktrace"]))
    LOGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "trace_slice*.log"]))
    CONFIGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "config_trace_slice_vktrace*.json"]))
    SNAPSHOTS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "*.ppm"]))

class TraceSliceVktrace(ParameterizedPlugin):
    def __init__(self, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str]):
        super().__init__(manifest_json, config_json, library_name, execution_mode, True)
    
    def add_arguments(self, parser : ArgumentParser):
        pass

    def valid_arguments(self, args_dict : Dict) -> bool:
        return True
            
    def create_run_info(self, args_dict : Dict) -> TraceSliceVktraceInfo:
        run_info = TraceSliceVktraceInfo()
        target_frames = args_dict.get("target_frames", [0])
        run_info = run_info.target_frame(target_frames[0] if target_frames else 0)
        run_info = run_info.begin_gid(args_dict.get("begin_gid", 0))
        run_info = run_info.end_gid(args_dict.get("end_gid", 0))
        return run_info
   
    def append_output_suffix(self, presentation_name : str, run_info : RunInfo) -> str:
        sep_sympol = "+" if presentation_name else ""
        return presentation_name + sep_sympol + f"{self._plugin_name}_{run_info.get_begin_gid()}_{run_info.get_end_gid()}"
    
    def get_image_snapshot_config_lines(self, run_info : RunInfo, test_type : TestType, platform : Platform) -> Dict:
        output_entry_path = r"${remote_workspace}" if platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM32, Platform.ARM64] else r"${workspace}"
        config_lines = {
            "target_frames" : [1],
            "output_entry_path" : output_entry_path
        }
        return config_lines

    def get_core_analyzer_config_lines(self, run_info : RunInfo, test_type : TestType, platform : Platform) -> Dict:
        output_entry_path = r"${remote_workspace}" if platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM32, Platform.ARM64] else r"${workspace}"
        return {
            "target_frames": [run_info.get_target_frame() + 2],
            "command_dependency_chain.enabled": True,
            "command_dependency_chain.output_entry_path": output_entry_path,
            "command_dependency_chain.json_file_name": "cmd_buf_objects.json"
        }
    
    def create_pipeline_patch(self, run_info : RunInfo, patch_options : PatchOptions) -> PipelinePatch:
        patch = PipelinePatch()
        patch = self._insert_slice_patch(patch, run_info, patch_options.test_type, patch_options.platform, patch_options.execution_mode)
        patch = self._insert_replay_patch(patch, run_info, patch_options.test_type, patch_options.platform, patch_options.execution_mode)
        patch = self._insert_report_patch(patch, run_info, patch_options.test_type, patch_options.platform, patch_options.execution_mode)
        return patch
    
    def _insert_slice_patch(self, patch : PipelinePatch, run_info : RunInfo, test_type : TestType, platform : Platform, execution_mode : str) -> PipelinePatch:
        patch.insert(PipelinePatchItem(MainlineId.UPDATE_CONFIGS_WITH_JQ, StageOperationType.APPEND, "StageUpdateConfigWithJQExpr", {
            "alias" : f"StageUpdate{self._plugin_name}ConfigWithJQExpr",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
        }))
        patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageUpdateConfigLines", {
            "alias" : f"StageUpdate{ImageSnapshot.__name__}Config",
            "config_path" : r"${workspace}/" + PluginManager.instance(PluginManager).get_plugin(ImageSnapshot.__name__)._config_json.get_file_name(),
            "lines" : self.get_image_snapshot_config_lines(run_info, test_type, platform)
        }))
        patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageUpdateConfigLines", {
            "alias" : f"StageUpdate{CoreAnalyzer.__name__}Config",
            "config_path" : r"${workspace}/" + PluginManager.instance(PluginManager).get_plugin(CoreAnalyzer.__name__)._config_json.get_file_name(),
            "lines" : self.get_core_analyzer_config_lines(run_info, test_type, platform)
        }))
        patch.insert(PipelinePatchItem(MainlineId.ENABLE_LAYER, StageOperationType.PREPEND, "StageOperateLayerEnvironment", {
            "layer_name" : "VK_LAYER_LUNARG_vktrace",
            "operate" : "insert"
        }))
        patch.insert(PipelinePatchItem(MainlineId.INSERT_LOAD_LIST, StageOperationType.REPLACE, "StageOperateEnvironment", {
            "key" : "debug.lepus.plugin.load.list" if platform in [Platform.ANDROID, Platform.ANDROID32] else "LEPUS_PLUGIN_LOAD_LIST", 
            "value" : self._plugin_name,
            "operate" : "insert"
        }))
        patch.insert(PipelinePatchItem(MainlineId.INSERT_LOAD_LIST, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.VKTRACE_TRACE_PATH_FILENAME" if platform in [Platform.ANDROID, Platform.ANDROID32] else "VKTRACE_TRACE_PATH_FILENAME", 
            "value" : r"${remote_workspace}/slice.vktrace",
            "operate" : "insert"
        }))
        patch.insert(PipelinePatchItem(MainlineId.INSERT_LOAD_LIST, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.VKTRACE_TRIM_TRIGGER" if platform in [Platform.ANDROID, Platform.ANDROID32] else "VKTRACE_TRIM_TRIGGER", 
            "value" : f"gid-{run_info.get_begin_gid()}-{run_info.get_end_gid()}",
            "operate" : "insert"
        }))
        patch.insert(PipelinePatchItem(MainlineId.INSERT_LOAD_LIST, StageOperationType.APPEND, "StageRemapLogFile", {
            "log_file_path" : r"${workspace}/trace_slice.log"
        }))
        core_analyzer = PluginManager.instance(PluginManager).get_plugin(CoreAnalyzer.__name__)
        push_file_dict = {
            r"${workspace}/replay.${content_type}" : r"${remote_workspace}/replay.${content_type}",
            os.path.join(r"${workspace}", self._config_json.get_file_name()) : os.path.join(r"${remote_workspace}", self._config_json.get_file_name()),
            os.path.join(r"${workspace}", self._manifest_json.get_file_name()) : os.path.join(r"${remote_workspace}", self._manifest_json.get_file_name()),
            os.path.join(r"${workspace}", core_analyzer._config_json.get_file_name()) : os.path.join(r"${remote_workspace}", core_analyzer._config_json.get_file_name()),
            os.path.join(r"${workspace}", core_analyzer._manifest_json.get_file_name()) : os.path.join(r"${remote_workspace}", core_analyzer._manifest_json.get_file_name())
        }
        if platform in [Platform.ARM32, Platform.ARM64]:
            push_file_dict[r"${lepus_home}/bin/arm64/vkreplay"] = r"${remote_workspace}/vkreplay"
            push_file_dict[r"${lepus_home}/lib/arm64/liblepus_core.so"] = r"${remote_workspace}/liblepus_core.so"
            push_file_dict[r"${lepus_home}/lib/arm64/libplugin_trace_slice_vktrace.so"] = r"${remote_workspace}/libplugin_trace_slice_vktrace.so"
            push_file_dict[r"${lepus_home}/lib/arm64/libplugin_core_analyzer.so"] = r"${remote_workspace}/libplugin_core_analyzer.so"
            push_file_dict[r"${lepus_home}/lib/arm64/libplugin_debugger.so"] = r"${remote_workspace}/libplugin_debugger.so"
            push_file_dict[r"${lepus_home}/lib/arm64/libVkLayer_arm_lepus.so"] = r"${remote_workspace}/libVkLayer_arm_lepus.so"
            push_file_dict[r"${lepus_home}/lib/arm64/VkLayer_arm_lepus.json"] = r"${remote_workspace}/VkLayer_arm_lepus.json"
            push_file_dict[r"${lepus_home}/lib/arm64/libVkLayer_vktrace_layer.so"] = r"${remote_workspace}/libVkLayer_vktrace_layer.so"
            push_file_dict[r"${lepus_home}/lib/arm64/VkLayer_vktrace_layer.json"] = r"${remote_workspace}/VkLayer_vktrace_layer.json"
        patch.insert(PipelinePatchItem(MainlineId.PUSH_FILES, StageOperationType.REPLACE, "StagePushFiles", {
            "src_dest_dict" : push_file_dict
        }))
        patch.insert(PipelinePatchItem(MainlineId.PULL_FILES, StageOperationType.REPLACE, "StagePullFiles", {
            "src_dest_dict" : {
                r"${remote_workspace}/slice.${content_type}" : r"${workspace}/slice.${content_type}"
            }
        }))
        patch.insert(PipelinePatchItem(MainlineId.INIT_FILE_BUNDLE, StageOperationType.REPLACE, "StageInitFileBundle", {
            "exit" : False
        }))
        patch.insert(PipelinePatchItem(MainlineId.CLEAN_LOAD_LIST, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.VKTRACE_TRACE_PATH_FILENAME" if platform in [Platform.ANDROID, Platform.ANDROID32] else "VKTRACE_TRACE_PATH_FILENAME", 
            "value" : "",
            "operate" : "clean"
        }))
        patch.insert(PipelinePatchItem(MainlineId.CLEAN_LOAD_LIST, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.VKTRACE_TRIM_TRIGGER" if platform in [Platform.ANDROID, Platform.ANDROID32] else "VKTRACE_TRIM_TRIGGER", 
            "value" : "",
            "operate" : "clean"
        }))
        if test_type in [TestType.PRECOMMIT, TestType.WEEKLY]:
            patch.insert(PipelinePatchItem(MainlineId.CLEAN_LOAD_LIST, StageOperationType.APPEND, "StageVerifyLogCrash", {
                "alias" : f"StageVerifySliceCrash",
                "verify_key" : VerifyKey.SLICE_CRASH_TEST.value
            }))
        return patch
    
    def _insert_replay_patch(self, patch : PipelinePatch, run_info : RunInfo, test_type : TestType, platform : Platform, execution_mode : str) -> PipelinePatch:
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageRemapLogFile", {
            "log_file_path" : r"${workspace}/trace_slice_replay.log"
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageOperateLepusEnvironment", {
            "manifest_path" : r"${remote_workspace}",
            "operate" : "insert"
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.lepus.plugin.load.list" if platform in [Platform.ANDROID, Platform.ANDROID32] else "LEPUS_PLUGIN_LOAD_LIST", 
            "value" : ImageSnapshot.__name__,
            "operate" : "insert"
        }))
        image_snapshot = PluginManager.instance(PluginManager).get_plugin(ImageSnapshot.__name__)
        push_file_dict = {
            r"${workspace}/slice.${content_type}" : r"${remote_workspace}/slice.${content_type}",
            os.path.join(r"${workspace}", image_snapshot._config_json.get_file_name()) : os.path.join(r"${remote_workspace}", image_snapshot._config_json.get_file_name()),
            os.path.join(r"${workspace}", image_snapshot._manifest_json.get_file_name()) : os.path.join(r"${remote_workspace}", image_snapshot._manifest_json.get_file_name()),
        }
        if platform in [Platform.ARM32, Platform.ARM64]:
            push_file_dict[r"${lepus_home}/lib/arm64/libplugin_image_snapshot.so"] = r"${remote_workspace}/libplugin_image_snapshot.so"
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StagePushFiles", {
            "src_dest_dict" : push_file_dict
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageReplayTrace", {
            "app_args_dict" : {
                "vktrace" : r"-headless true -o ${remote_workspace}/slice.${content_type}" if platform in [Platform.ARM32, Platform.ARM64] 
                        else r"-o ${remote_workspace}/slice.${content_type}",
            }
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StagePullFiles", {
            "src_dest_dict" : {
                r"${remote_workspace}/*.ppm" : r"${workspace}",
                r"${remote_workspace}/*.bin" : r"${workspace}"
            }
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageOperateEnvironment", {
            "key" : "debug.lepus.plugin.load.list" if platform in [Platform.ANDROID, Platform.ANDROID32] else "LEPUS_PLUGIN_LOAD_LIST", 
            "value" : "",
            "operate" : "clean"
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageOperateLepusEnvironment", {
            "manifest_path" : r"${remote_workspace}",
            "operate" : "clean"
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageCleanUpRemoteWorkspace"))
        if test_type in [TestType.PRECOMMIT, TestType.WEEKLY]:
            patch.insert(PipelinePatchItem(MainlineId.INIT_REPORT_BUNDLE, StageOperationType.REPLACE, "StageInitTestFarmReport", {
                "alias" : f"StageInitTestFarmReport"
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageVerifyLogCrash", {
                "alias" : f"StageVerifyReplayCrash",
                "verify_key" : VerifyKey.REPLAY_CRASH_TEST.value
            }))
        return patch

    def _insert_report_patch(self, patch : PipelinePatch, run_info : RunInfo, test_type : TestType, platform : Platform, execution_mode : str) -> PipelinePatch:
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
            "alias" : "StageCreateReportLink",
            "file_generator_cls" : "SymlinkGenerator",
            "modify_kwargs" : { 
                "src_patterns" : [
                    TraceSliceVktraceFilePattern.LOGS.value,
                    TraceSliceVktraceFilePattern.CONFIGS.value,
                    TraceSliceVktraceFilePattern.SNAPSHOTS.value
                ],
                "dst_patterns" : [
                    TraceSliceVktraceHugoFilePattern.LOGS_LINK.value,
                    TraceSliceVktraceHugoFilePattern.CONFIGS_LINK.value,
                    TraceSliceVktraceHugoFilePattern.SNAPSHOTS_LINK.value
                ]
            }
        }, priority=9))
        return patch
    
    def get_replay_output_patterns(self, run_info : RunInfo) -> Dict[FilePattern, FilePriority]:
        return {
            TraceSliceVktraceFilePattern.SLICE_FILES.value : FilePriority.OPTIONAL,
            TraceSliceVktraceFilePattern.LOGS.value : FilePriority.REQUIRED,
            TraceSliceVktraceFilePattern.CONFIGS.value : FilePriority.REQUIRED,
            TraceSliceVktraceFilePattern.SNAPSHOTS.value : FilePriority.OPTIONAL,
        }

    def get_home_blocks(self, profile: str = "service"):
        from plugin.home_blocks_utils import TableColumnSpec, text_col, link_list, build_table

        def snake_to_pascal(s: str) -> str:
            return ''.join(word.capitalize() for word in s.lower().split('_'))

        if profile == "service":
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frame())),
                TableColumnSpec("Begin GID", text_col(lambda rp, ri: ri.get_begin_gid())),
                TableColumnSpec("End GID", text_col(lambda rp, ri: ri.get_end_gid())),
                TableColumnSpec("Log File Paths", link_list(TraceSliceVktraceHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(TraceSliceVktraceHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Slice Files", link_list(TraceSliceVktraceHugoFilePattern.SLICE_FILES_LINK.value)),
                TableColumnSpec("Snapshot Files", link_list(TraceSliceVktraceHugoFilePattern.SNAPSHOTS_LINK.value)),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Trace Slice (VKTRACE)", "level": 2}},
                build_table(headers, columns),
            ]
        if profile == "precommit":
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frame())),
                TableColumnSpec("Begin GID", text_col(lambda rp, ri: ri.get_begin_gid())),
                TableColumnSpec("End GID", text_col(lambda rp, ri: ri.get_end_gid())),
                TableColumnSpec(
                    "Slice Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.SLICE_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Replay Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Golden Image Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.GOLDEN_IMAGE_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec("Log File Paths", link_list(TraceSliceVktraceHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(TraceSliceVktraceHugoFilePattern.CONFIGS_LINK.value)),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Trace Slice (VKTRACE)", "level": 2}},
                build_table(headers, columns),
            ]
        if profile == "weekly":
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frame())),
                TableColumnSpec("Begin GID", text_col(lambda rp, ri: ri.get_begin_gid())),
                TableColumnSpec("End GID", text_col(lambda rp, ri: ri.get_end_gid())),
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec("Priority", text_col(lambda rp, ri: rp.content.get_priority())),
                TableColumnSpec("Tags", text_col(lambda rp, ri: rp.content.get_fiter_tags(ri.get_target_frame(), "bragi-3.1") + rp.content.get_fiter_tags(ri.get_target_frame(), "bragi-current"))),
                TableColumnSpec("Slice Crash Test", text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.SLICE_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                TableColumnSpec("Replay Crash Test", text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                TableColumnSpec("Golden Image Test", text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.GOLDEN_IMAGE_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                TableColumnSpec("Log File Paths", link_list(TraceSliceVktraceHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(TraceSliceVktraceHugoFilePattern.CONFIGS_LINK.value)),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Trace Slice (VKTRACE)", "level": 2}},
                build_table(headers, columns),
            ]
        return []

    def apply_config_json(self, plugin_args_dict : Dict, plugin_name : str, config_json_str : str) -> Dict:
        try:
            config = json.loads(config_json_str)
        except json.JSONDecodeError as e:
            logger.error(f"[ERROR] Invalid --config-json value: {e}")
            exit(1)

        if not isinstance(config, dict):
            logger.error("[ERROR] Invalid --config-json: top-level value must be an object.")
            exit(1)

        required_fields = ["target_frames", "begin_gid", "end_gid", "slice_pass_count"]
        missing = [f for f in required_fields if f not in config]
        if missing:
            logger.error(f"[ERROR] --config-json missing required field(s): {', '.join(missing)}.")
            exit(1)

        if not isinstance(config["target_frames"], list) or not config["target_frames"] or not all(isinstance(f, int) for f in config["target_frames"]):
            logger.error("[ERROR] --config-json 'target_frames' must be a non-empty integer list.")
            exit(1)

        for field in ["begin_gid", "end_gid", "slice_pass_count"]:
            if not isinstance(config[field], int):
                logger.error(f"[ERROR] --config-json '{field}' must be an integer.")
                exit(1)
        if config["slice_pass_count"] <= 0:
            logger.error("[ERROR] --config-json 'slice_pass_count' must be > 0.")
            exit(1)

        args = plugin_args_dict[plugin_name]
        cjq = args.get("config_jq_expr", {})
        cjq["$.begin_gid"] = config["begin_gid"]
        cjq["$.end_gid"] = config["end_gid"]
        args["config_jq_expr"] = cjq

        args["target_frames"] = config["target_frames"]
        args["begin_gid"] = config["begin_gid"]
        args["end_gid"] = config["end_gid"]

        plugin_args_dict[plugin_name] = args
        return plugin_args_dict
