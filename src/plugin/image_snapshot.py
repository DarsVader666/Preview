import fnmatch
from plugin.plugin import *
from plugin.run_info import *
from pipeline.pipeline_mainline import *

@dataclass
class ImageSnapshotPatchOptions(PatchOptions):
    # Whether to append StageVerifyGoldenImage at pipeline end.
    verify_golden_image: bool

class ImageSnapshotInfo(RunInfo):
    target_frames : List[int]

class ImageSnapshotFilePattern(Enum):
    PPM_SNAPSHOT = FilePattern("*.ppm")
    BIN_SNAPSHOT = FilePattern("*.bin")

class ImageSnapshot(ParameterizedPlugin):
    def __init__(self, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str]):
        super().__init__(manifest_json, config_json, library_name, execution_mode)
    
    def add_arguments(self, parser : ArgumentParser):
        parser.add_argument("--target-frames", default=[], type=int, nargs="+")

    def create_run_info(self, arg_dict : Dict) -> ImageSnapshotInfo:
        run_info = ImageSnapshotInfo()
        run_info = run_info.target_frames(arg_dict["target_frames"]) if "target_frames" in arg_dict else run_info.target_frames([])
        return run_info

    def create_patch_options(self, test_type : TestType, platform : Platform, execution_mode : str, is_retrace : bool) -> PatchOptions:
        # Backward-compatible default: only test-farm flows verify golden images.
        verify_golden_image = test_type in [TestType.PRECOMMIT, TestType.WEEKLY]
        return ImageSnapshotPatchOptions(test_type, platform, execution_mode, is_retrace, verify_golden_image=verify_golden_image)
    
    def create_pipeline_patch(self, run_info : RunInfo, patch_options : PatchOptions) -> PipelinePatch:
        patch = PipelinePatch()
        patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageUpdateConfigLines", {
            "alias" : f"StageUpdate{self._plugin_name}Config",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
            "lines" : self.get_config_update_lines(run_info, patch_options.test_type, patch_options.platform)
        }))
        if patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.LOAD_CONFIG_DYNC, StageOperationType.APPEND, "StageOverrideConfigWithInformation", {
                "alias" : f"StageUpdate{self._plugin_name}ConfigWithInfo",
                "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
                "override_field" : "override_image_snapshot_config"
            }))
        patch.insert(PipelinePatchItem(MainlineId.UPDATE_CONFIGS_WITH_JQ, StageOperationType.APPEND, "StageUpdateConfigWithJQExpr", {
            "alias" : f"StageUpdate{self._plugin_name}ConfigWithJQExpr",
            "config_path" : r"${workspace}/" + self._config_json.get_file_name(),
        }))
        if not patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.PUSH_FILES, StageOperationType.APPEND, "StagePushFiles", {
                "alias" : f"StagePush{self._plugin_name}Lib",
                "src_dest_dict" : {
                    r"${lepus_home}/lib/android/libplugin_image_snapshot.so" : "/data/local/debug/vulkan/libplugin_image_snapshot.so"
                }
            }))
        if not patch_options.is_retrace:
            patch.insert(PipelinePatchItem(MainlineId.CLEAN_WORKSPACE, StageOperationType.APPEND, "StageRemoveRemoteFiles", {
                "alias" : f"StageClean{self._plugin_name}Lib",
                "paths" : [
                    "/data/local/debug/vulkan/libplugin_image_snapshot.so"
                ]
            }))
        verify_golden_image = getattr(patch_options, "verify_golden_image", patch_options.test_type in [TestType.PRECOMMIT, TestType.WEEKLY])
        if verify_golden_image:
            patch.insert(PipelinePatchItem(MainlineId.PIPELINE_END, StageOperationType.APPEND, "StageVerifyGoldenImage", {
                "alias" : f"StageVerifyGoldenImage"
            }, priority=1))
        return patch
    
    def get_config_update_lines(self, run_info : RunInfo, test_type : TestType, platform : Platform) -> Dict:
        output_entry_path = r"${remote_workspace}" if platform in [Platform.ANDROID, Platform.ANDROID32, Platform.ARM32, Platform.ARM64] else r"${workspace}"
        config_lines = {
            "target_frames" : f"{run_info.get_target_frames()}",
            "output_entry_path" : output_entry_path
        }
        return config_lines
    
    def get_replay_output_patterns(self, run_info : RunInfo) -> Dict[FilePattern, FilePriority]:
        return {
            ImageSnapshotFilePattern.BIN_SNAPSHOT.value : FilePriority.OPTIONAL,
            ImageSnapshotFilePattern.PPM_SNAPSHOT.value : FilePriority.OPTIONAL
        }