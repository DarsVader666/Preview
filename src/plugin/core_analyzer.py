import fnmatch
from plugin.plugin import *
from plugin.run_info import *
from pipeline.pipeline_description import *
from pipeline.pipeline_mainline import *
from report_generator.hugo_pattern import *

class CoreAnalyzerInfo(RunInfo):
    target_frames : List[int] 
    static : bool
    resource_footprint: bool
    command_dependency_chain: bool

class CoreAnalyzerFilePattern(Enum):
    # This flag is rp json file name
    RP_GRAPH = FilePattern("*rp_graph.*.json", "rp_graph.json")
    RP_GRAPH_GOLDEN = FilePattern("*golden_rp_graph.*.json", "goldenrp_graph.json")
    CMD_BUF_OBJECTS = FilePattern("*cmd_buf_objects.json")
    # This flag is resource_footprint json file name
    RESOURCE_FOOTPRINT = FilePattern("*resource_footprint.json*", "resource_footprint.json")
    RESOURCE_FOOTPRINT_GOLDEN = FilePattern("*golden_resource_footprint.json*", "golden_resource_footprint.json")
    ALL_DEP_GRAPHS = FilePattern("*dep_graphs/*", "dep_graphs")
    DEPENDENCY_LOCAL_GRAPH = FilePattern("*frame_*_node_*_dep*")
    DEPENDENCY_GRAPH = FilePattern("*frame_*_dep*")
    NO_DEPENDENCY_GRAPH = FilePattern("*frame_*_no_dep*")
    CROSS_FRAME_GRAPH = FilePattern("*cross_frame_*_dep*")
    # This flag is the dirname of shaders
    SHADER = FilePattern("*shaders/*", "shaders")
    SHADER_TAR = FilePattern("*shaders.tar.gz")
    SNAPSHOT = FilePattern("*snapshot/*.png", "snapshot")
    THUMBNAILS = FilePattern("*thumbnails/*.png", "thumbnails")
    LOGS = FilePattern("*replay_run_output.log", "replay_run_output.log")
    CONFIGS = FilePattern("*config_core_analyzer*.json", "configs")
    DEBUG_MARKER = FilePattern("*debug_marker.json", "debug_marker.json")

class CoreAnalyzerHugoFilePattern(Enum):
    RP_GRAPH_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "rp_graph.*.json"]))
    RP_GRAPH_GOLDEN_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "golden_rp_graph.*.json"]))
    RESOURCE_FOOTPRINT_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "resource_footprint.json*"]))
    RESOURCE_FOOTPRINT_GOLDEN_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "golden_resource_footprint.json*"]))
    SNAPSHOT_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "snapshot/*"]))
    THUMBNAILS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "thumbnails/*"]))
    ALL_DEP_GRAPHS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "dependency/*"]))
    SHADER_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "shaders.tar.gz"]))
    RENDERPASS_CONTENT = FilePattern("*renderpass/*", "renderpass")
    LOGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "replay_run_output.log"]))
    CONFIGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "config_core_analyzer*.json"]))
    DEBUG_MARKER_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "debug_marker.json"]))

@dataclass
class CoreAnalyzerPatchOptions(PatchOptions):
    is_graph_generate : bool
    is_report_generate : bool

# The parameterized plugin's name should be same as the name in manifest
class CoreAnalyzer(ParameterizedPlugin):

    def __init__(self, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str]):
        super().__init__(manifest_json, config_json, library_name, execution_mode)

    def add_arguments(self, parser : ArgumentParser):
        parser.add_argument("--target-frames", default=[], type=int, nargs="+")
        parser.add_argument("--resource-footprint", action="store_true")

    def create_run_info(self, arg_dict : Dict) -> CoreAnalyzerInfo:
        run_info = CoreAnalyzerInfo()
        run_info = run_info.target_frames(arg_dict["target_frames"]) if "target_frames" in arg_dict else run_info.target_frames([])
        run_info = run_info.static(arg_dict["static"]) if "static" in arg_dict else run_info.static(False)
        run_info = run_info.resource_footprint(arg_dict["resource_footprint"]) if "resource_footprint" in arg_dict else run_info.resource_footprint(False)
        run_info = run_info.command_dependency_chain(arg_dict["command_dependency_chain"]) if "command_dependency_chain" in arg_dict else run_info.command_dependency_chain(False)
        run_info = run_info.run_args("").app_env_dict({}).config_jq_expressions({})
        return run_info
    
    def append_output_suffix(self, presentation_name : str, run_info : RunInfo) -> str:
        sep_sympol = "+" if presentation_name else ""
        static_suffix = "static" if run_info.get_static() else "layer"
        return presentation_name + sep_sympol + f"{self._plugin_name}_{static_suffix}"
    
    def get_config_lines(self, run_info : RunInfo, test_type : TestType, platform : Platform) -> Dict:
        output_entry_path = r"${remote_workspace}" if platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM32, Platform.ARM64] else r"${workspace}"
        config_lines = {
            "shader_dump.enabled" : True,
            "shader_dump.output_entry_path" : f"{output_entry_path}/{CoreAnalyzerFilePattern.SHADER.value.flag}",
            "target_frames" : f"{run_info.get_target_frames()}",
            "renderpass_analyzer.enabled" : True,
            "renderpass_analyzer.render_access.output" : True,
            "renderpass_analyzer.tolerance_frame_count" : 5,
            "renderpass_analyzer.output_entry_path" : output_entry_path,
            "renderpass_analyzer.json_file_name" : CoreAnalyzerFilePattern.RP_GRAPH.value.flag,
            "resource_footprint.enabled" : f"{run_info.get_resource_footprint()}",
            "resource_footprint.output_entry_path" : output_entry_path,
            "resource_footprint.compress_json_file" : True,
            "resource_footprint.json_file_name" : CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value.flag,
            "debug_marker.output": True, # By default enable debug marker output
            "debug_marker.output_entry_path": output_entry_path,
            "debug_marker.json_file_name": CoreAnalyzerFilePattern.DEBUG_MARKER.value.flag
        }
        if test_type in [TestType.PRECOMMIT, TestType.WEEKLY]:
            config_lines["resource_footprint.enabled"] = True
            config_lines["renderpass_analyzer.render_access.output"] = True
        return config_lines
    
    def create_patch_options(self, test_type : TestType, platform : Platform, execution_mode : str, is_retrace : bool) -> PatchOptions:
        is_graph_generate = False if test_type in [TestType.WEEKLY, TestType.PRECOMMIT] else True
        is_report_generate = is_graph_generate
        return CoreAnalyzerPatchOptions(test_type, platform, execution_mode, is_retrace, is_graph_generate=is_graph_generate, is_report_generate=is_report_generate)

    def create_pipeline_patch(self, run_info : RunInfo, patch_options : CoreAnalyzerPatchOptions) -> PipelinePatch:
        patch = PipelinePatch()
        patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageUpdateConfigLines", {
            "alias" : f"StageUpdate{self._plugin_name}Config",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
            "lines" : self.get_config_lines(run_info, patch_options.test_type, patch_options.platform)
        }))
        if patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageOverrideConfigWithInformation", {
                "alias" : f"StageUpdate{self._plugin_name}ConfigWithInfo",
                "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
                "override_field" : "override_core_anaylzer_config"
            }))
        patch.insert(PipelinePatchItem(MainlineId.UPDATE_CONFIGS_WITH_JQ, StageOperationType.APPEND, "StageUpdateConfigWithJQExpr", {
            "alias" : f"StageUpdate{self._plugin_name}ConfigWithJQExpr",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
        }))
        if patch_options.platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM64, Platform.ARM32]:
            patch.insert(PipelinePatchItem(MainlineId.CLEAN_WORKSPACE_BEFORE_START, StageOperationType.APPEND, "StageRunCommandLines", {
                "alias" : f"StagePrepareShaderDirectory",
                "cmds" : [" ".join(["mkdir", r"${remote_workspace}/" + CoreAnalyzerFilePattern.SHADER.value.flag])],
            }))
        elif patch_options.execution_mode == "static_analyzer":
            patch.insert(PipelinePatchItem(MainlineId.STATIC_ANALYSIS, StageOperationType.PREPEND, "StageRunCommandLines", {
                "alias" : f"StagePrepareShaderDirectory",
                "cmds" : [" ".join(["mkdir", r"${workspace}/" + CoreAnalyzerFilePattern.SHADER.value.flag])],
            }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
            "alias" : "StageCreateReportLink",
            "file_generator_cls" : "SymlinkGenerator",
            "modify_kwargs" : { 
                "src_patterns" : [
                    CoreAnalyzerFilePattern.RP_GRAPH.value,
                    CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value,
                    CoreAnalyzerFilePattern.LOGS.value,
                    CoreAnalyzerFilePattern.CONFIGS.value
                ],
                "dst_patterns" : [
                    CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value,
                    CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value,
                    CoreAnalyzerHugoFilePattern.LOGS_LINK.value,
                    CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value
                ]
            }
        }))
        if not patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.PUSH_FILES, StageOperationType.APPEND, "StagePushFiles", {
                "alias" : f"StagePush{self._plugin_name}Lib",
                "src_dest_dict" : {
                    r"${lepus_home}/lib/android/libplugin_core_analyzer.so" : "/data/local/debug/vulkan/libplugin_core_analyzer.so"
                }
            }))
        if patch_options.is_graph_generate:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFiles", {
                "alias" : "StageGenerateDependencyGraph",
                "file_generator_cls" : "DependencyGraphGenerator"
            }))
        if patch_options.is_report_generate:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFiles", {
                    "alias" : "StageGenerateShaderTar",
                    "file_generator_cls" : "ShaderCompressor"
            }))
            if patch_options.execution_mode != "static_analyzer":
                patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFiles", {
                    "alias" : "StageGenerateThumbnails",
                    "file_generator_cls" : "PPMConvertor"
                }))
                patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFiles", {
                    "alias" : "StageGenerateSnapshot",
                    "file_generator_cls" : "PPMConvertor",
                    "modify_kwargs" : { "thumbnail" : False }
                }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
                "alias" : "StageCreateReportLink",
                "file_generator_cls" : "SymlinkGenerator",
                "modify_kwargs" : { 
                    "src_patterns" : [
                        CoreAnalyzerFilePattern.SNAPSHOT.value,
                        CoreAnalyzerFilePattern.THUMBNAILS.value,
                        CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value,
                        CoreAnalyzerFilePattern.SHADER_TAR.value,
                        CoreAnalyzerFilePattern.DEBUG_MARKER.value
                    ],
                    "dst_patterns" : [
                        CoreAnalyzerHugoFilePattern.SNAPSHOT_LINK.value,
                        CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value,
                        CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value,
                        CoreAnalyzerHugoFilePattern.SHADER_LINK.value,
                        CoreAnalyzerHugoFilePattern.DEBUG_MARKER_LINK.value
                    ]
                }
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageInitCoreAnalyzerReportParsers", {
                "alias" : f"StageInitCoreAnalyzerReportParsers",
                "rp_parser" : True,
                "footprint_parser" : run_info.get_resource_footprint(),
                "debug_marker_parser" : True
            }))
            if run_info.get_resource_footprint():
                patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateResourceFootprintReport", {
                    "alias" : "StageGenerateResourceFootprintReport"
                }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateRenderpassReport", {
                "alias" : "StageGenerateRenderpassReport"
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateDebugMarkerReport", {
                "alias" : "StageGenerateDebugMarkerReport"
            }))
        if not patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.CLEAN_WORKSPACE, StageOperationType.APPEND, "StageRemoveRemoteFiles", {
                "alias" : f"StageClean{self._plugin_name}Lib",
                "paths" : [
                    "/data/local/debug/vulkan/libplugin_core_analyzer.so"
                ]
            }))
        if patch_options.test_type in [TestType.PRECOMMIT, TestType.WEEKLY]:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageCopyGoldenFiles", {
                "alias" : "StageCopyGoldenFiles",
                "execution_mode" : patch_options.execution_mode,
                "relative_path" : run_info.get_target_frames()[0],
                "src_patterns" : [
                    CoreAnalyzerFilePattern.RP_GRAPH.value,
                    CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value
                ],
                "dst_patterns" : [
                    CoreAnalyzerFilePattern.RP_GRAPH_GOLDEN.value,
                    CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT_GOLDEN.value,
                ]
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
                "alias" : "StageCreateGoldenLink",
                "file_generator_cls" : "SymlinkGenerator",
                "modify_kwargs" : { 
                    "src_patterns" : [
                        CoreAnalyzerFilePattern.RP_GRAPH_GOLDEN.value,
                        CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT_GOLDEN.value
                    ],
                    "dst_patterns" : [
                        CoreAnalyzerHugoFilePattern.RP_GRAPH_GOLDEN_LINK.value,
                        CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_GOLDEN_LINK.value
                    ]
                }
            }))
            patch.insert(PipelinePatchItem(MainlineId.INIT_REPORT_BUNDLE, StageOperationType.REPLACE, "StageInitTestFarmReport", {
                "alias" : f"StageInitTestFarmReport"
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageVerifyLogCrash", {
                "alias" : f"StageVerifyLogCrash",
                "verify_key" : VerifyKey.REPLAY_CRASH_TEST.value
            }))
            if patch_options.execution_mode == "static_analyzer":
                patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageVerifyGoldenCpp", {
                    "alias" : f"StageVerifyGoldenCpp"
                }))
                patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageVerifyGoldenResourceFootprint", {
                    "alias" : f"StageVerifyGoldenResourceFootprint"
                }))
        return patch
    
    def get_replay_output_patterns(self, run_info : RunInfo) -> Dict[FilePattern, FilePriority]:
        resource_footprint_priority = FilePriority.REQUIRED if run_info.get_resource_footprint() else FilePriority.OPTIONAL
        return {
            CoreAnalyzerFilePattern.RP_GRAPH.value : FilePriority.REQUIRED,
            CoreAnalyzerFilePattern.CONFIGS.value : FilePriority.REQUIRED,
            CoreAnalyzerFilePattern.LOGS.value : FilePriority.OPTIONAL,
            CoreAnalyzerFilePattern.SHADER.value : FilePriority.OPTIONAL,
            CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value : resource_footprint_priority,
            CoreAnalyzerFilePattern.CMD_BUF_OBJECTS.value : FilePriority.OPTIONAL,
            CoreAnalyzerFilePattern.DEBUG_MARKER.value : FilePriority.OPTIONAL
        }
    
    def get_home_blocks(self, profile: str = "service") -> List[Dict[str, Any]]:
        """
        Builds home page block specs (declarative) for different profiles using shared helpers.
        Profiles:
          - service: single table
          - precommit: single table with verify result columns
          - weekly: two tables (static, layer) sharing the same columns
        """
        from plugin.home_blocks_utils import (
            TableColumnSpec,
            text_col,
            link_list,
            link_list_multi,
            build_table,
        )

        def snake_to_pascal(s: str) -> str:
            return ''.join(word.capitalize() for word in s.lower().split('_'))

        if profile == "service":
            # Columns: Log Files, Config Files, Target Frames, Running Method, Result Files
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Log Files", link_list(CoreAnalyzerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config Files", link_list(CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Target Frames", text_col(lambda rp, ri: ri.get_target_frames())),
                TableColumnSpec("Running Method", text_col(lambda rp, ri: "merged (static + snapshots from layer)" if getattr(rp.task, "execution_mode", None) == "merged" else ("static" if ri.get_static() else "layer"))),
                TableColumnSpec(
                    "Result Files",
                    lambda rp, ri: link_list_multi(
                        [
                            CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value,
                            CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value,
                        ]
                    )(rp, ri),
                ),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Core Analyzer", "level": 2}},
                build_table(headers, columns),
            ]

        if profile == "precommit":
            # Headers must match existing output exactly
            static_columns : List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frames())),
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec(
                    "Static Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Cpp Golden File Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.CPP_GOLDEN_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Resource Footprint Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.RESOURCE_FOOTPRINT_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec("Log File Paths", link_list(CoreAnalyzerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Rp File Paths", link_list(CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value)),
                TableColumnSpec("Rp Golden File Paths", link_list(CoreAnalyzerHugoFilePattern.RP_GRAPH_GOLDEN_LINK.value)),
                TableColumnSpec("Resource Footprint File Paths", link_list(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value)),
                TableColumnSpec("Resource Footprint Golden File Paths", link_list(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_GOLDEN_LINK.value))
            ]
            layer_columns : List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frames())),
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec(
                    "Layer Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec("Log File Paths", link_list(CoreAnalyzerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Rp File Paths", link_list(CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value))
            ]
            static_table = build_table([c.header for c in static_columns], static_columns, row_filter=lambda rp, ri: ri.get_static())
            layer_table = build_table([c.header for c in layer_columns], layer_columns, row_filter=lambda rp, ri: not ri.get_static())
            return [
                {"type": "HeadingBlock", "args": {"text": "Core Analyzer (Static)", "level": 2}},
                static_table,
                {"type": "HeadingBlock", "args": {"text": "Core Analyzer (Layer)", "level": 2}},
                layer_table,
            ]

        if profile == "weekly":
            # Shared weekly columns
            static_columns: List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frames())),
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec("Priority", text_col(lambda rp, ri: rp.content.get_priority())),
                TableColumnSpec(
                    "Tags",
                    text_col(
                        lambda rp, ri: rp.content.get_fiter_tags(ri.get_target_frames()[0], "bragi-3.1")
                        + rp.content.get_fiter_tags(ri.get_target_frames()[0], "bragi-current")
                    ),
                ),
                TableColumnSpec(
                    "Static Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Cpp Golden File Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.CPP_GOLDEN_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec(
                    "Resource Footprint Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.RESOURCE_FOOTPRINT_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec("Log File Paths", link_list(CoreAnalyzerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Rp File Paths", link_list(CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value)),
                TableColumnSpec("Rp Golden File Paths", link_list(CoreAnalyzerHugoFilePattern.RP_GRAPH_GOLDEN_LINK.value)),
                TableColumnSpec("Resource Footprint File Paths", link_list(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value)),
                TableColumnSpec("Resource Footprint Golden File Paths", link_list(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_GOLDEN_LINK.value))
            ]

            layer_columns: List[TableColumnSpec] = [
                TableColumnSpec("Content Name", text_col(lambda rp, ri: rp.content_name)),
                TableColumnSpec("Target Frame", text_col(lambda rp, ri: ri.get_target_frames())),
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec("Priority", text_col(lambda rp, ri: rp.content.get_priority())),
                TableColumnSpec(
                    "Tags",
                    text_col(
                        lambda rp, ri: rp.content.get_fiter_tags(ri.get_target_frames()[0], "bragi-3.1")
                        + rp.content.get_fiter_tags(ri.get_target_frames()[0], "bragi-current")
                    ),
                ),
                TableColumnSpec(
                    "Layer Crash Test",
                    text_col(lambda rp, ri: snake_to_pascal(rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value))),
                ),
                TableColumnSpec("Log File Paths", link_list(CoreAnalyzerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value)),
            ]
            static_table = build_table([c.header for c in static_columns], static_columns, row_filter=lambda rp, ri: ri.get_static())
            layer_table = build_table([c.header for c in layer_columns], layer_columns, row_filter=lambda rp, ri: not ri.get_static())
            return [
                {"type": "HeadingBlock", "args": {"text": "Core Analyzer (Static)", "level": 2}},
                static_table,
                {"type": "HeadingBlock", "args": {"text": "Core Analyzer (Layer)", "level": 2}},
                layer_table,
            ]
        return []