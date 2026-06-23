import fnmatch
from file_ops.file import *
from plugin.plugin import *
from plugin.run_info import *
from pipeline.pipeline_mainline import *
from report_generator.hugo_pattern import *

class MemoryProfilerInfo(RunInfo):
    static : bool

class MemoryProfilerFilePattern(Enum):
    # This flag is memory footprint json file name
    MEMORY_FOOTPRINT = FilePattern("*memory_footprint.*.json", "memory_footprint.json")
    ALL_MEMORY_GRAPH = FilePattern("*device_uid_*")
    MEMORY_HEAP_GID_GRAPH = FilePattern("*device_uid_*_heap_*_gid.*")
    MEMORY_HEAP_FRAME_GRAPH = FilePattern("*device_uid_*_heap_*_frame.*")
    LOGS = FilePattern("*replay_run_output.log", "replay_run_output.log")
    CONFIGS = FilePattern("*config_memory_profiler*.json", "configs")

class MemoryProfilerHugoFilePattern(Enum):
    MEMORY_FOOTPRINT_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value.fill(["", "*"])]))
    MEMORY_HEAP_GID_GRAPH_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "mem_gid/*"]))
    MEMORY_HEAP_FRAME_GRAPH_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "mem_frame/*"]))
    MEMORY_RESULTS_DIR = FilePattern("*/memory/*", "memory")
    LOGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "replay_run_output.log"]))
    CONFIGS_LINK = FilePattern(HugoFilePattern.STATIC_FILES.value.fill(["*", "config_memory_profiler*.json"]))

@dataclass
class MemoryProfilerPatchOptions(PatchOptions):
    is_graph_generate : bool
    is_report_generate : bool

class MemoryProfiler(ParameterizedPlugin):
    def __init__(self, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str]):
        super().__init__(manifest_json, config_json, library_name, execution_mode)

    def add_arguments(self, parser : ArgumentParser):
        pass

    def create_run_info(self, arg_dict : Dict) -> MemoryProfilerInfo:
        run_info = MemoryProfilerInfo()
        run_info = run_info.static(arg_dict["static"]) if "static" in arg_dict else run_info.static(False)
        return run_info
    
    def append_output_suffix(self, presentation_name : str, run_info : RunInfo) -> str:
        sep_sympol = "+" if presentation_name else ""
        static_suffix = "static" if run_info.get_static() else "layer"
        return presentation_name + sep_sympol + f"{self._plugin_name}_{static_suffix}"
    
    def create_patch_options(self, test_type : TestType, platform : Platform, execution_mode : str, is_retrace : bool) -> PatchOptions:
        is_graph_generate = False if test_type in [TestType.WEEKLY, TestType.PRECOMMIT] else True
        is_report_generate = is_graph_generate
        return MemoryProfilerPatchOptions(test_type, platform, execution_mode, is_retrace, is_graph_generate=is_graph_generate, is_report_generate=is_report_generate)

    def create_pipeline_patch(self, run_info : RunInfo, patch_options : MemoryProfilerPatchOptions) -> PipelinePatch:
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
                "override_field" : "override_memory_profiler_config"
            }))
        patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageUpdateConfigWithJQExpr", {
            "alias" : f"StageUpdate{self._plugin_name}ConfigWithJQExpr",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
        }))
        patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
            "alias" : "StageCreateReportLink",
            "file_generator_cls" : "SymlinkGenerator",
            "modify_kwargs" : { 
                "src_patterns" : [
                    MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value,
                    MemoryProfilerFilePattern.LOGS.value,
                    MemoryProfilerFilePattern.CONFIGS.value
                ],
                "dst_patterns" : [
                    MemoryProfilerHugoFilePattern.MEMORY_FOOTPRINT_LINK.value,
                    MemoryProfilerHugoFilePattern.LOGS_LINK.value,
                    MemoryProfilerHugoFilePattern.CONFIGS_LINK.value
                ]
            }
        }))
        if patch_options.is_graph_generate:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFiles", {
                "alias" : "StageGenerateMemoryProfilerGraph",
                "file_generator_cls" : "MemoryProfilerGraphGenerator"
            }))
        if patch_options.is_report_generate:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateFilesToReport", {
                "alias" : "StageCreateReportLink",
                "file_generator_cls" : "SymlinkGenerator",
                "modify_kwargs" : { 
                    "src_patterns" : [
                        MemoryProfilerFilePattern.MEMORY_HEAP_GID_GRAPH.value,
                        MemoryProfilerFilePattern.MEMORY_HEAP_FRAME_GRAPH.value,
                    ],
                    "dst_patterns" : [
                        MemoryProfilerHugoFilePattern.MEMORY_HEAP_GID_GRAPH_LINK.value,
                        MemoryProfilerHugoFilePattern.MEMORY_HEAP_FRAME_GRAPH_LINK.value,
                    ]
                }
            }))
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageGenerateMemoryProfilerReport", {
                "alias" : "StageGenerateMemoryProfilerReport"
            }))
        if patch_options.test_type in [TestType.PRECOMMIT, TestType.WEEKLY]:
            patch.insert(PipelinePatchItem(MainlineId.INIT_REPORT_BUNDLE, StageOperationType.REPLACE, "StageInitTestFarmReport", {
                "alias" : f"StageInitTestFarmReport"
            }))
            patch.insert(PipelinePatchItem(MainlineId.CLEAN_WORKSPACE, StageOperationType.APPEND, "StageVerifyLogCrash", {
                "alias" : f"StageVerifyLogCrash",
                "verify_key" : VerifyKey.REPLAY_CRASH_TEST.value
            }))
            if patch_options.execution_mode == "static_analyzer":
                patch.insert(PipelinePatchItem(MainlineId.CLEAN_WORKSPACE, StageOperationType.APPEND, "StageVerifyGoldenCpp", {
                    "alias" : f"StageVerifyGoldenCpp"
                }))
        return patch
    
    def get_config_lines(self, run_info : RunInfo, test_type : TestType, platform : Platform) -> Dict:
        output_entry_path = r"${remote_workspace}" if platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM32, Platform.ARM64] else r"${workspace}"
        config_lines = {
            "footprint.json_file_name": MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value.flag,
            "footprint.compress_json_file" : False,
            "footprint.output_entry_path" : output_entry_path
        }
        return config_lines

    def get_replay_output_patterns(self, run_info : RunInfo) -> Dict[FilePattern, FilePriority]:
        return {
            MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value : FilePriority.REQUIRED,
            MemoryProfilerFilePattern.CONFIGS.value : FilePriority.REQUIRED,
        }
    
    def get_home_blocks(self, profile: str = "service") -> List[Dict[str, Any]]:
        """
        Builds MemoryProfiler home page blocks.
        Profiles:
          - service: single table (Log Files, Config Files, Running Method, Result Files)
          - precommit: single table (Tier, Static Crash Test, Cpp Golden File Test, Layer Crash Test, Log File Paths, Config File Paths)
          - weekly: currently no blocks (returns empty list)
        """
        from plugin.home_blocks_utils import (
            TableColumnSpec,
            text_col,
            link_list,
            build_table,
        )

        # Service profile
        if profile == "service":
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Log Files", link_list(MemoryProfilerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config Files", link_list(MemoryProfilerHugoFilePattern.CONFIGS_LINK.value)),
                TableColumnSpec("Running Method", text_col(lambda rp, ri: "static" if ri.get_static() else "layer")),
                TableColumnSpec("Result Files", link_list(MemoryProfilerHugoFilePattern.MEMORY_FOOTPRINT_LINK.value)),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Memory Profiler", "level": 2}},
                build_table(headers, columns),
            ]

        # Precommit profile
        if profile == "precommit":
            # Target Frame intentionally omitted (not available for MemoryProfiler per requirements)
            columns: List[TableColumnSpec] = [
                TableColumnSpec("Tier", text_col(lambda rp, ri: rp.content.get_tier())),
                TableColumnSpec(
                    "Static Crash Test",
                    text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.STATIC_TEST.value, VerifyResult.VERIFIER_FAIL.value)),
                ),
                TableColumnSpec(
                    "Cpp Golden File Test",
                    text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.CPP_GOLDEN_TEST.value, VerifyResult.VERIFIER_FAIL.value)),
                ),
                TableColumnSpec(
                    "Layer Crash Test",
                    text_col(lambda rp, ri: rp.verify_result.get(VerifyKey.REPLAY_CRASH_TEST.value, VerifyResult.VERIFIER_FAIL.value)),
                ),
                TableColumnSpec("Log File Paths", link_list(MemoryProfilerHugoFilePattern.LOGS_LINK.value)),
                TableColumnSpec("Config File Paths", link_list(MemoryProfilerHugoFilePattern.CONFIGS_LINK.value)),
            ]
            headers = [c.header for c in columns]
            return [
                {"type": "HeadingBlock", "args": {"text": "Memory Profiler", "level": 2}},
                build_table(headers, columns),
            ]

        # Weekly profile: no blocks defined yet
        if profile == "weekly":
            return []

        return []