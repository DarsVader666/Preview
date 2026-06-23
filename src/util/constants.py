from typing import List
from enum import Enum

vkreplay_options = [
    ("-o", "--Open"),
    ("-l", "--NumLoops"),
    ("-lsf", "--LoopStartFrame"),
    ("-lef", "--LoopEndFrame"),
    ("-c", "--CompatibilityMode"),
    ("-s", "--Screenshot"),
    ("-sf", "--ScreenshotFormat"),
    ("-ds", "--DisplayServer"),
    ("-sp", "--ScreenshotPrefix"),
    ("-pt", "--EnablePortabilityTableSupport"),
    ("-mma", "--SelfManageMemoryAllocation"),
    ("-pltf", "--PreloadTraceFile"),
    ("-headless", "--Headless"),
    ("-v", "--Verbosity"),
    ("-fdaf", "--forceDisableAF"),
    ("-fbw", "--finishBeforeSwap"),
    ("-pmp", "--memoryPercentage"),
    ("-sccf", "--scCompressFlag"),
    ("-intimgcf", "--intImgCompressFlag"),
    ("-extimgcf", "--extImgCompressFlag"),
    ("-prm", "--premapping"),
    ("-epc", "--enablePipelineCache"),
    ("-pcp", "--pipelineCachePath"),
    ("-fsii", "--forceSyncImgIdx"),
    ("-vsyncoff", "--VsyncOff"),
    ("-x", "--ExitOnAnyError"),
    ("-drcr", "--disableRQAndRTPCaptureReplay"),
    ("-spc", "--specialPatternConfig"),
    ("-tsf", "--TriggerScriptOnFrame"),
    ("-tsp", "--scriptPath"),
    ("-pc", "--printCurrentPacketIndex"),
    ("-evsc", "--enableVirtualSwapchain"),
    ("-vscpm", "--enableVscPerfMode"),
    ("-fvrs", "--forceVariableRateShading"),
    ("-sccr", "--scCompressRate"),
    ("-imgcf", "--imgCompressFlag"),
    ("-imgcr", "--imgCompressRate"),
    ("-cafb", "--convertAndroidFrameBoundary"),
    ("-ocdf", "--overrideCreateDeviceFeatures")
]

gfxr_options = [
    ("-h", "--help"),
    ("-p", "--push-file"),
    ("-sfa", "--skip-failed-allocations"),
    ("-opcd", "--omit-pipeline-cache-data"),
    ("--onhb", "--omit-null-hardware-buffers"),
    ("--mfr", "--measurement-frame-range"),
    ("--vssb", "--virtual-swapchain-skip-blit"),
    ("--sgfs", "--skip-get-fence-status"),
    ("--sgfr", "--skip-get-fence-ranges"),
    # This is not gfxr original option, is used to help parse argument
    ("", "--trace-file")
]

REMOTE_ARM64_HOME_ENTRY = "/root/lepus_service"
REMOTE_ANDROID_ROOT_HOME_ENTRY = "/data/local"
REMOTE_WORKSPACE_FOLDER = "work_tmp"
DEFAULT_TOLERANCE_FRAME = 5

class ConfigKey(Enum):
    STANDARD_CONTENT_REPO            = "standard_content_repo"
    CUSTOM_CONTENT_REPO              = "custom_content_repo"
    STANDARD_CONTENT_LIST_FILE_PATH  = "standard_content_list_file_path"
    CUSTOM_CONTENT_LIST_FILE_PATH    = "custom_content_list_file_path"
    CONTENT_GIDS_FILE_PATH           = "content_gids_file_path"
    CONTENT_INFORMATION_FILE_PATH    = "content_information_file_path"
    TRACE_FILE_ENTRY                 = "trace_file_entry"
    ARCHIVE_FILE_ENTRY               = "archive_file_entry"
    GOLDEN_FILE_ENTRY                = "golden_file_entry"
    SERVICE_OUTPUT_FILE_ENTRY        = "output_file_entry"
    ANDROID_OUTPUT_FILE_ENTRY        = "android_output_file_entry"
    LEPUS_HOME_ENTRY                 = "lepus_home_entry"
    PIPELINE_CONFIG_ENTRY            = "pipeline_config_entry"
    
    STATIC_ANALYZER_BIN              = "static_analyzer_bin"
    VKREPLAY_MD5                     = "vkreplay_md5"
    VKREPLAY_APK                     = "vkreplay_apk"
    VKREPLAY_LINUX_BIN               = "vkreplay_linux_bin"
    GFXR_MD5                         = "gfxr_md5"
    GFXR_APK                         = "gfxr_apk"
    GFXR_LINUX_BIN                   = "gfxr_linux_bin"

    HUGO_BIN                         = "hugo_bin"
    REPORT_BASEURL                   = "report_baseurl"
    REPORT_DEPLOYMENT_MODE           = "report_deployment_mode"

class InternalPlugin(Enum):
    IMAGE_SNAPSHOT = "ImageSnapshot"
    CORE_ANALYSIS = "CoreAnalyzer"
    MEMORY_PROFILER = "MemoryProfiler"
    TRACE_SLICE_GFXR = "TraceSliceGfxr"
    TRACE_SLICE_VKTRACE = "TraceSliceVktrace"

    @staticmethod
    def is_internal(plugin_name : str) -> bool:
        return plugin_name in [plugin.value for plugin in InternalPlugin]
    
    @staticmethod
    def sort_plugin_names(plugin_names : List[str]) -> List[str]:
        enum_order = list(InternalPlugin.__members__.keys())
        def sort_key(item):
            if item in InternalPlugin.__members__:
                return (0, enum_order.index(item))
            else:
                return (1, item)
        return sorted(plugin_names, key=sort_key)

class AppType(Enum):
    VKTRACE = "vktrace"
    GFXR = "gfxr"
    OTHER = "other"

class FileType(Enum):
    JSON = "json"
    PYTHON = "python"
    VKTRACE = "vktrace"
    GFXR = "gfxr"
    EXE = "exe"
    DIR = "dir"
    LOG = "log"
    BIN = "bin"
    PPM = "ppm"
    PNG = "png"
    SVG = "svg"
    SYMLINK = "symlink"
    GZ = "gz"
    UNKNOWN = "unknown"

    def get_file_type(value: str):
        try:
            return FileType(value)
        except ValueError:
            return FileType.UNKNOWN

class Platform(Enum):
    X64 = "x64"
    X86 = "x86"
    ARM64 = "arm64"
    ARM32 = "arm32"
    ANDROID = "android"
    ANDROID32 = "android32"

    @staticmethod
    def is_android_platform(platform : str) -> bool:
        return platform in [Platform.ANDROID.value, Platform.ANDROID32.value]
    
    @staticmethod
    def is_arm_platform(platform : str) -> bool:
        return platform in [Platform.ARM32.value, Platform.ARM64.value]

    @staticmethod
    def is_linux_platform(platform : str) -> bool:
        return platform in [Platform.X64.value, Platform.X86.value, Platform.ARM32.value, Platform.ARM64.value]

class Operate(Enum):
    INSERT = "insert"
    DELETE = "delete"
    CLEAN = "clean"

class SERVICE(Enum):
    SERVICE = "service"
    TEST_FARM = "test_farm"

class TestType(Enum):
    WEEKLY = "weekly"
    PRECOMMIT = "precommit"
    SERVICE = "service"

class VerifyResult(Enum):
    PASS = "pass"
    FAIL = "fail"
    NO_OUTPUT = "no_output"          # No output    
    VERIFIER_FAIL = "verifier_fail"  # Error happens when verify

class VerifyKey(Enum):
    STATIC_TEST = "static_test"
    GOLDEN_IMAGE_TEST = "golden_image_test"
    CPP_GOLDEN_TEST = "cpp_golden_test"
    SLICE_CRASH_TEST = "slice_crash_test"
    REPLAY_CRASH_TEST = "replay_crash_test"
    PAGE_GOLDEN_TEST = "page_golden_test"
    RESOURCE_FOOTPRINT_TEST = "resource_footprint_test"
    SERVICE_CRASH_TEST = "service_crash_test"
