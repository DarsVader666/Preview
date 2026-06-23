import glob
import sys
import requests
import importlib
from typing import Tuple, List
from jsonpath_ng import *
from jsonpath_ng import parse
from pathlib import Path
from report_generator.debug_marker_generator import DebugMarkerReportGenerator
from report_generator.debug_marker_parser import DebugMarkerParser
from report_generator.footprint_generator import FootprintPaths, ResourceFootprintReportGenerator
from report_generator.footprint_parser import ResourceFootprintParser
from report_generator.hugo_controller import HugoController
from report_generator.memory_generator import MemoryReportGenerator
from report_generator.memory_parser import MemoryParser
from util.verifier import *
from util.constants import *
from util.app_argument import *
from util.environment_manager import *
from util.app_executor import *
from util.device_manager import *
from report_generator.renderpass_parser import RpResultDataParser
from report_generator.renderpass_generator import RenderpassReportGenerator
from file_ops.file_bundle import *

class StageVaring:
    def __init__(self, task : Task):
        self.log_file_path = os.path.join(task.workspace.absolute_path, f'replay_run_output.log')
        log_file = LogFile(self.log_file_path)
        if not log_file.exist:
            log_file.create(recursive=True)
        self.all_log_file_paths = [self.log_file_path]
        self.verify_result = {}
        self.page_url = ""
        self.report_bundle = None
        self.report_output_manager = None
        self.report_controller = None
        self.rp_result_data_parser = None
        self.debug_marker_parser = None
        self.footprint_parser = None

class PipelineStage:
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        self._stage_varing = None
        self._task = task
        self._alias = alias
        self._variable_resolve_func = variable_resolve_func

    def run(self):
        pass

    def name(self):
        return self._alias if self._alias else self.__class__.__name__
    
class StageDebug(PipelineStage):
    def __init__(self, task : Task, test_text : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._test_text = test_text

    def run(self):
        logger.debug(f"[DEBUG] {self._test_text}.")

class StageCopyFiles(PipelineStage):
    def __init__(self, task : Task, src_dest_dict : Dict[str, str], alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._src_dest_dict = src_dest_dict

    def run(self):
        for src , dest in self._src_dest_dict.items():
            shutil.copy(src, dest)

class StagePushFiles(PipelineStage):
    def __init__(self, task : Task, src_dest_dict : Dict[str, str], alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._src_dest_dict = src_dest_dict

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            for src, dest in self._src_dest_dict.items():
                files = glob.glob(src)
                if len(files) <= 0:
                    logger.warning(f"[WARNING] Can not search {src} while pushing files.")
                for file in files:
                    self._task.device.adb_push(file, dest)
        elif isinstance(self._task.device, ARM64Device):
            for src, dest in self._src_dest_dict.items():
                files = glob.glob(src)
                if len(files) <= 0:
                    logger.warning(f"[WARNING] Can not search {src} while pushing files.")
                for file in files:
                    self._task.device.push(file, dest)
        else:
            logger.warning("[WARNING] Can not push files to a non remote device.")

class StagePushTraceFile(PipelineStage):
    def __init__(self, task : TraceReplayTask, dest : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._dest = dest

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            trace_file_path = self._task.content.absolute_path
            self._task.device.adb_push(trace_file_path, self._dest)
        elif isinstance(self._task.device, ARM64Device):
            trace_file_path = self._task.content.absolute_path
            self._task.device.push(trace_file_path, self._dest)
        else:
            logger.warning("[WARNING] Can not push files to a non android device.")

class StageCopyTraceFile(PipelineStage):
    def __init__(self, task : TraceReplayTask, dest : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._dest = dest

    def run(self):
        if isinstance(self._task, TraceReplayTask):
            trace_file_path = self._task.content.absolute_path
            shutil.copy(trace_file_path, self._dest)
        else:
            logger.warning("[WARNING] Copy trace file only support on trace replay task.")

class StageGetTraceFile(PipelineStage):
    def __init__(self, task : TraceReplayTask, dest : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._dest = dest
    
    def run(self):
        if isinstance(self._task, TraceReplayTask):
            trace_file_path = self._task.content.absolute_path
            if self._task.content.type.value == FileType.GFXR.value:
                self._opt_trace_file(trace_file_path, self._dest)
            else:
                shutil.copy(trace_file_path, self._dest)
        else:
            logger.warning("[WARNING] Copy trace file only support on trace replay task.")

    def _opt_trace_file(self, trace_file_path : str, output_file_path : str):
        log_file = LogFile(self._stage_varing.log_file_path)
        if self._task.content.is_rq_or_rtp():
            logger.info(f"[INFO] Start to optimize the content {self._task.content.content_name}.")
            gfxr_optimize_app = GenericFile(os.path.join(self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value], "tools", "gfxrecon-optimize"))
            executor = AppExecutorLinux(self._task.device, log_file, gfxr_optimize_app)
            executor.run_app(f"{trace_file_path} {output_file_path}")
            if executor.run_result != 'pass':
                shutil.copy(trace_file_path, self._dest)
            logger.info(f"[INFO] Optimization for the content {self._task.content.content_name} finished.")
        else:
            shutil.copy(trace_file_path, self._dest)
            logger.info(f"[INFO] Skip the optimization stage for content {self._task.content.content_name}.")

class StagePullFiles(PipelineStage):
    def __init__(self, task : Task, src_dest_dict : Dict[str, str], alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._src_dest_dict = src_dest_dict

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            for src, dest in self._src_dest_dict.items():
                base_name = os.path.basename(src)
                if "*" == base_name:
                    src_dir_path = os.path.dirname(src)
                    result = self._task.device.adb_shell([f'find {src_dir_path} -name "{base_name}"'])
                    remote_files = result.stdout.splitlines()
                    for file in remote_files:
                        if file == src_dir_path:
                            continue
                        self._task.device.adb_pull(file, dest)
                elif "*" in base_name:
                    src_dir_path = os.path.dirname(src)
                    self._task.device.adb_pull_with_wildcard(src_dir_path, dest, base_name)
                else:
                    self._task.device.adb_pull(src, dest)
        elif isinstance(self._task.device, ARM64Device):
            for src, dest in self._src_dest_dict.items():
                base_name = os.path.basename(src)
                if "*" == base_name:
                    src_dir_path = os.path.dirname(src)
                    result = self._task.device.run_command([f'find {src_dir_path} -name "{base_name}"'])
                    remote_files = result["stdout"].splitlines()
                    for file in remote_files:
                        if file == src_dir_path:
                            continue
                        self._task.device.pull(file, dest)
                elif "*" in base_name:
                    src_dir_path = os.path.dirname(src)
                    self._task.device.pull_with_wildcard(src_dir_path, dest, base_name)
                else:
                    self._task.device.pull(src, dest)
        else:
            logger.warning("[WARNING] Can not pull files from a non remote device.")

class StagePullAllOutputs(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        workspace = self._task.workspace
        if isinstance(self._task.device, AndroidDevice):
            for file in self._list_remote_files():
                if self._is_excluded(file):
                    continue
                if self._task.device.adb_shell([f"ls -A {file}"], verbosity=False).stdout.strip() == "":
                    continue
                self._task.device.adb_pull(file, workspace.absolute_path)
        elif isinstance(self._task.device, ARM64Device):
            for file in self._list_remote_files():
                if self._is_excluded(os.path.basename(file)):
                    continue
                if self._task.device.run_command([f"ls -A {file}"], verbosity=False)["stdout"].strip() == "":
                    continue
                self._task.device.pull(file, workspace.absolute_path)
        else:
            logger.warning("[WARNING] Can not pull files from a non remote device.")

    def _list_remote_files(self) -> List[str]:
        if isinstance(self._task.device, AndroidDevice):
            remote_workspace = self._task.device.workspace
            result = self._task.device.adb_shell([f'find {remote_workspace.absolute_path} -mindepth 1 -maxdepth 1'])
            remote_files = result.stdout.splitlines()
            if result.returncode != 0:
                logger.error(f"[ERROR] Can not find files in {remote_workspace}.")
            return remote_files
        elif isinstance(self._task.device, ARM64Device):
            remote_workspace = self._task.device.workspace
            result = self._task.device.run_command([f'find {remote_workspace.absolute_path} -mindepth 1 -maxdepth 1'])
            remote_files = result["stdout"].splitlines()
            return remote_files
        else:
            logger.warning("[WARNING] Can not list files from a non remote device.")
            return []
        
    def _is_excluded(self, filename):
        exclude_patterns = [
            r"config_.*\.json",
            r"lepus_plugin_.*_manifest\.json",
            r"replay\..*",
            r"replay_opt\..*",
            r"slice_org_opt\..*",
            r"slice_opt\..*",
            r"liblepus_core\.so",
            r"libplugin_.*\.so",
            r"libVkLayer_.*\.so",
            r"VkLayer_.*\.json",
            r"vkreplay",
            r"gfxrecon-replay"
        ]
        base = os.path.basename(filename)
        return any(re.fullmatch(pattern, base) for pattern in exclude_patterns)

class StageRemoveFiles(PipelineStage):
    def __init__(self, task : Task, file_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._file_path = file_path

    def run(self):
        file_paths = glob.glob(self._file_path)
        for file_path in file_paths:
            file = GenericFile(file_path)
            file.remove()

class StageRemoveRemoteFiles(PipelineStage):
    def __init__(self, task : Task, paths : List[str], alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._paths = paths

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            for path in self._paths:
                self._task.device.adb_remove_directory(path, verbosity=True)
        elif isinstance(self._task.device, ARM64Device):
            for path in self._paths:
                self._task.device.remove_directory(path, verbosity=True)
        else:
            logger.warning("[WARNING] Can not pull files from a non remote device.")

class StageMountFolder(PipelineStage):
    def __init__(self, task : Task, local_folder_path : str, remote_folder_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._local_folder_path = local_folder_path
        self._remote_folder_path = remote_folder_path

    def run(self):
        if isinstance(self._task.device, ARM64Device):
            self._task.device.mount(self._local_folder_path, self._remote_folder_path)
        else:
            logger.warning("[WARNING] Can not mount folder from a non arm device.")

class StageUnmountFolder(PipelineStage):
    def __init__(self, task : Task, local_folder_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._local_folder_path = local_folder_path

    def run(self):
        if isinstance(self._task.device, ARM64Device):
            self._task.device.unmount(self._local_folder_path)
        else:
            logger.warning("[WARNING] Can not unmount folder from a non arm device.") 

class StageCleanUpRemoteWorkspace(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            logger.info(f"[INFO] Clean up the remote workspace {self._task.device.workspace.absolute_path}.")
            self._task.device.clean_workspace()
            FileManager.instance(FileManager).prepare_android_workspace(self._task.device)
        elif isinstance(self._task.device, ARM64Device):
            logger.info(f"[INFO] Clean up the remote workspace {self._task.device.workspace.absolute_path}.")
            self._task.device.clean_workspace()
            FileManager.instance(FileManager).prepare_arm64_workspace(self._task.device)
        else:
            logger.warning("[WARNING] Remote workspace only exist on android device.")

class StageRemapLogFile(PipelineStage):
    def __init__(self, task : Task, log_file_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._log_file_path = log_file_path
    
    def run(self):
        new_log_file = LogFile(self._log_file_path)
        if not new_log_file.exist():
            new_log_file.create()
        self._stage_varing.log_file_path = self._log_file_path
        self._stage_varing.all_log_file_paths.append(self._log_file_path)

class StageReplayTrace(PipelineStage):
    def __init__(self, task : TraceReplayTask, app_args_dict : Dict[str, str], information_args_key=None, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._env_config = task.env_config
        if self._task.content.type.value == FileType.VKTRACE.value:
            self._app_args_str = app_args_dict[FileType.VKTRACE.value]
        elif self._task.content.type.value == FileType.GFXR.value:
            self._app_args_str = app_args_dict[FileType.GFXR.value]
        else:
            self._app_args_str = ""
        self._information_args_key = information_args_key
    
    def run(self):
        self._app_executor, self._app_name = self.__init_app_executor()
        if isinstance(self._task.device, AndroidDevice) and not self._task.device.is_app_installed(self._app_executor.get_package_name()):
            logger.error(f'[ERROR] {self._app_executor.get_package_name()} is not installed.')
            return
        self._app_executor.run_app(self._build_run_args())
        logger.info(f'[INFO] Vulkan app {self._app_name} run finished.')

    def _get_default_args(self) -> AppArgument:
        trace_file_path = self._task.content.absolute_path
        if self._task.content.type.value == FileType.VKTRACE.value:
            app_args = AppArgument(f"-o {trace_file_path}", vkreplay_options)
            return app_args
        elif self._task.content.type.value == FileType.GFXR.value:
            app_args = AppArgument(f"--trace-file {trace_file_path}", gfxr_options)
            return app_args
        return AppArgument('')

    # Priority (Default < Pipeline < Content Information < Entry Input)
    def _build_run_args(self) -> str:
        key_alias_list = vkreplay_options if self._task.content.type.value == FileType.VKTRACE.value else gfxr_options
        # Default args
        default_args = self._get_default_args()
        # Update Pipeline's args
        default_args.update(AppArgument(self._app_args_str, key_alias_list))
        # Update Information's args
        if self._information_args_key:
            addition_args, exclusion_args = self._task.content.read_information_args(self._information_args_key)
            addition_args_rec = AppArgument(addition_args.format(), key_alias_list)
            execlusion_args_rec = AppArgument(exclusion_args.format(), key_alias_list)
            default_args.update(addition_args_rec)
            default_args.exclude(execlusion_args_rec)
        # Update Entry's args
        for plugin in self._task.get_plugins():
            run_args = self._task.get_run_info_dict()[plugin].get_run_args()
            if run_args:
                task_app_arg = AppArgument(run_args, key_alias_list)
                default_args.update(task_app_arg)
        formatted_args = default_args.format()
        logger.info(f'[INFO] Build app args: {formatted_args}')
        return f'--es args "{formatted_args}"' if self._task.platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value] else formatted_args
    
    def __init_app_executor(self) -> Tuple[AppExecutor, str]:
        if self._task.platform.value in [Platform.X64.value, Platform.X86.value]:
            log_file = LogFile(self._stage_varing.log_file_path)
            if not isinstance(self._task.device, X64Device):
                logger.error(f"[ERROR] Task of content {self._task.content.content_name} is dispatched to wrong device {self._task.device}.")
            vulkan_app_path = self._env_config[ConfigKey.VKREPLAY_LINUX_BIN.value] if self._task.content.type.value == FileType.VKTRACE.value else self._env_config[ConfigKey.GFXR_LINUX_BIN.value]
            executor = AppExecutorLinux(self._task.device, log_file, GenericFile(vulkan_app_path))
            return executor, executor._vulkan_app.base_name
        elif self._task.platform.value in [Platform.ARM32.value, Platform.ARM64.value]:
            log_file = LogFile(self._stage_varing.log_file_path)
            if not isinstance(self._task.device, ARM64Device):
                logger.error(f"[ERROR] Task of content {self._task.content.content_name} is dispatched to wrong device {self._task.device}.")
            vulkan_app_base_name = os.path.basename(self._env_config[ConfigKey.VKREPLAY_LINUX_BIN.value]) if self._task.content.type.value == FileType.VKTRACE.value else os.path.basename(self._env_config[ConfigKey.GFXR_LINUX_BIN.value])
            vulkan_app_path = os.path.join(self._task.device.workspace.absolute_path, vulkan_app_base_name)
            executor = AppExecutorARM(self._task.device, log_file, GenericFile(vulkan_app_path))
            return executor, executor._vulkan_app.base_name
        elif self._task.platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            log_file = LogFile(self._stage_varing.log_file_path)
            if not isinstance(self._task.device, AndroidDevice):
                logger.error(f"[ERROR] Task of content {self._task.content.content_name} is dispatched to wrong device {self._task.device}.")
            app_package_name = "com.example.vkreplay" if self._task.content.type.value == FileType.VKTRACE.value else "com.lunarg.gfxreconstruct.replay"
            process_running_func = self.__is_vkreplay_running if self._task.content.type.value == FileType.VKTRACE.value else None
            executor = AppExecutorAndroid(self._task.device, log_file, app_package_name, process_running_func=process_running_func)
            return executor, executor.get_package_name()
        else:
            logger.error(f"[ERROR] Task platform {self._task.platform.value} is not support.")
            return None, None

    def __is_vkreplay_running(self):
        log_file = LogFile(self._stage_varing.log_file_path)
        log_output = subprocess.run(['cat', log_file.absolute_path], capture_output=True, text=True).stdout 
        if '--------- beginning of crash' in log_output:
            return False
        if InternalPlugin.TRACE_SLICE_VKTRACE.value in self._task.get_plugins():
            log_output = subprocess.run(['cat', log_file.absolute_path], capture_output=True, text=True).stdout 
            if 'vkreplay_main returned 0' in log_output or 'Render Pass trim finished' in log_output:
                return False
        pid_cmd = ['adb', '-s', self._task.device.serial, 'shell', 'pidof', self._app_executor.get_package_name()]
        result = subprocess.run(pid_cmd, text=True, capture_output=True)
        return result.stdout.strip() != ''
    
    def __get_config_tolerance(self):
        core_analyzer_config = JsonFile(os.path.join(self._task.workspace.absolute_path, "config_core_analyzer.json"))
        if core_analyzer_config.exist():
            if "renderpass_analyzer" in core_analyzer_config.content and "tolerance_frame_count" in core_analyzer_config["renderpass_analyzer"]:
                return core_analyzer_config["renderpass_analyzer"]["tolerance_frame_count"]
        return DEFAULT_TOLERANCE_FRAME
    
class StageStaticAnalysis(PipelineStage):
    def __init__(self, task : TraceReplayTask, app_args : str = "", alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._app_args_str = app_args
    
    def run(self):
        if not isinstance(self._task.device, X64Device):
            logger.error(f"[ERROR] Task of content {self._task.content.content_name} is dispatched to wrong device {self._task.platform.value}.")
        static_analyzer = GenericFile(self._task.env_config[ConfigKey.STATIC_ANALYZER_BIN.value])
        log_file = LogFile(self._stage_varing.log_file_path)
        app_executor = AppExecutorLinux(self._task.device, log_file, static_analyzer)
        app_executor.run_app(self._build_run_args())
        logger.info(f'[INFO] Vulkan app {app_executor._vulkan_app.base_name} run finished.')
    
    def _build_run_args(self) -> str:
        trace_file_path = self._task.content.absolute_path
        default_args = AppArgument(f"-i {trace_file_path}")
        default_args.update(AppArgument(self._app_args_str))
        formatted_args = default_args.format()
        logger.info(f'[INFO] Build app args: {formatted_args}')
        return formatted_args

# Binary app is package name if platform is android
class StageRunBinaryApp(PipelineStage):
    def __init__(self, task : Task, binary_app='', app_args='', alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._binary_app = binary_app
        self._app_args = app_args

    def run(self):
        self._app_executor, self._app_name = self.__init_app_executor()
        self._app_executor.run_app(self._build_run_args())

    def _build_run_args(self) -> str:
        default_args = AppArgument('')
        # Update Pipeline args
        default_args.update(AppArgument(self._app_args))
        # Update Entry args
        for plugin in self._task.get_plugins():
            run_args = self._task.get_run_info_dict()[plugin].get_run_args()
            if run_args:
                task_app_arg = AppArgument(run_args)
                default_args.update(task_app_arg)
        formatted_args = default_args.format()
        logger.info(f'[INFO] Build app args: {formatted_args}')
        return formatted_args
    
    def __init_app_executor(self) -> Tuple[AppExecutor, str]:
        log_file = LogFile(self._stage_varing.log_file_path)
        if Platform.is_linux_platform(self._task.platform.value):
            binary_app = GenericFile(self._binary_app) if self._binary_app else self._task.vulkan_app
            executor = AppExecutorLinux(self._task.device, log_file, binary_app, process_running_func=self.__is_binary_app_running)
            return executor, executor._vulkan_app.base_name
        elif Platform.is_android_platform(self._task.platform.value):
            binary_app = self._binary_app if self._binary_app else self._task.vulkan_app
            executor = AppExecutorAndroid(self._task.device, log_file, binary_app.absolute_path, process_running_func=self.__is_binary_app_running)
            return executor, executor.get_package_name()

    # TODO plugin_finish_text
    def __is_binary_app_running(self):
        log_file = LogFile(self._stage_varing.log_file_path)
        log_output = subprocess.run(['cat', log_file.absolute_path], capture_output=True, text=True).stdout
        plugin_finish_text = "PluginManager: All plugins unregister"
        if plugin_finish_text in log_output:
            return False
        if Platform.is_linux_platform(self._task.platform.value):
            return self._app_executor.process.poll() is None 
        if Platform.is_android_platform(self._task.platform.value):
            pid_cmd = ['adb', '-s', self._task.device.serial, 'shell', 'pidof', self._app_executor.get_package_name()]
            result = subprocess.run(pid_cmd, text=True, capture_output=True)
        return result.stdout.strip() != ''

# The manifest will be loaded before loading config
# The default output config name is the config name in manifest
class StageLoadConfig(PipelineStage):
    def __init__(self, task : Task, manifest_name : str, output_name=None, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._manifest_name = manifest_name
        self._output_name = output_name

    def run(self):
        config_file_path = os.path.join(self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value], 'config')
        manifest_src = JsonFile(os.path.join(config_file_path, self._manifest_name))
        manifest_dst = JsonFile(os.path.join(self._task.workspace.absolute_path, self._manifest_name)) 
        manifest_dst.create_from(manifest_src)
        config_template = JsonFile(os.path.join(config_file_path, manifest_src["config_file"]))
        output_config_name = self._output_name if self._output_name else manifest_src["config_file"]
        config = JsonFile(os.path.join(self._task.workspace.absolute_path, output_config_name))
        config.create_from(config_template, recursive=True)

# The format of the manifest must be the default
class StageLoadConfigDync(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

    def run(self):
        for plugin in self._task.get_plugins():
            self._load_config(plugin)
    
    def _load_config(self, plugin : Plugin):
        config_file_path = os.path.join(self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value], 'config')
        plugin_name = plugin.get_plugin_name()
        manifest_file_name = plugin._manifest_json.get_file_name()
        config_file_name = plugin._config_json.get_file_name()
        if not manifest_file_name:
            raise RuntimeError(f"[ERROR] plugin_manifest_file_map missing entry for plugin: {plugin_name}")
        manifest_src = JsonFile(os.path.join(config_file_path, manifest_file_name))
        manifest_dst = JsonFile(os.path.join(self._task.workspace.absolute_path, manifest_file_name)) 
        manifest_dst.create_from(manifest_src)
        config_template = JsonFile(os.path.join(config_file_path, config_file_name))
        config = JsonFile(os.path.join(self._task.workspace.absolute_path, config_file_name))
        config.create_from(config_template, recursive=True)
        # Dependency
        dependencies = manifest_src["dependencies"]
        for dependency in dependencies:
            plugin = PluginManager.instance(PluginManager).get_plugin(dependency)
            self._load_config(plugin)

class StageUpdateConfigLine(PipelineStage):
    def __init__(self, task : Task, config_path : str, expression : str, value : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._config_path = config_path
        self._expression = expression
        self._value = value

    def run(self):
        config = JsonFile(self._config_path)
        if not config.exist():
            logger.warning(f"[WARNING] Can not update a non-existent file {self._config.absolute_path}.")
            return
        content = config.content
        parse(self._expression).update(content, self._value)
        config._modify_json_file(content)

class StageUpdateConfigLines(PipelineStage):
    def __init__(self, task : Task, config_path : str, lines : Dict[str, str], verbosity=False, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._config_path = config_path
        self._lines = lines
        self._verbosity = verbosity

    def run(self):
        config = JsonFile(self._config_path)
        if not config.exist():
            if self._verbosity:
                logger.warning(f"[WARNING] Can not update a non-existent file {config.absolute_path}.")
            return 
        content = config.content
        for key, value in self._lines.items():
            parse(key).update(content, value)
        config._modify_json_file(content)

class StageUpdateConfigsWithJQExpr(PipelineStage):
    def __init__(self, task : Task, config_home_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._config_home_path = config_home_path

    def run(self):
        run_info_dict = self._task.get_run_info_dict()
        for plugin, run_info in run_info_dict.items():
            config_path = os.path.join(self._config_home_path, plugin._config_json.get_file_name())
            config = JsonFile(config_path)
            if not config.exist():
                logger.warning(f"[WARNING] Can not update a non-existent file {config.absolute_path}.")
                return 
            content = config.content
            for key, value in run_info.get_config_jq_expressions().items():
                if value is not None:
                    v = self._variable_resolve_func(value) if self._variable_resolve_func else value
                    parse(key).update(content, v)
            config._modify_json_file(content)

class StageUpdateConfigWithJQExpr(PipelineStage):
    def __init__(self, task : Task, config_path : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._config_path = config_path

    def run(self):
        config = JsonFile(self._config_path)
        if not config.exist():
            logger.warning(f"[WARNING] Can not update a non-existent file {config.absolute_path}.")
            return 
        content = config.content
        # Fetch all the plugin configurations, only the correspongding plugins that attend the pipeline 
        # will be fetched out.
        plugin_configs = {
            plugin.get_plugin_name(): {
                "config_file_name": plugin._config_json.get_file_name(),
                "manifest_file_name": plugin._manifest_json.get_file_name()
            }
            for plugin in self._task.get_plugins()
        }
        config_basename = os.path.basename(self._config_path)
        plugin_name = None
        for name, conf in plugin_configs.items():
            if conf["config_file_name"] == config_basename:
                plugin_name = name
                break
        if not plugin_name:
            logger.warning(f"[WARNING] Can not find plugin name for config file {self._config_path}.")
            return
        plugin = PluginManager.instance(PluginManager).get_plugin(plugin_name)
        for key, value in self._task.get_run_info_dict()[plugin].get_config_jq_expressions().items():
            if value is not None:
                v = self._variable_resolve_func(value) if self._variable_resolve_func else value
                parse(key).update(content, v)
        config._modify_json_file(content)

# The override_field in content inforamation will override config with this stage
class StageOverrideConfigWithInformation(PipelineStage):
    def __init__(self, task : Task, config_path : str, override_field : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._config_path = config_path
        self._override_field = override_field

    def run(self):
        if isinstance(self._task, TraceReplayTask):
            config = JsonFile(self._config_path)
            if not config.exist():
                logger.warning(f"[WARNING] Can not update a non-existent file {config.absolute_path}.")
                return 
            if self._override_field in self._task.content.content_information:
                override_dict = self._task.content.content_information[self._override_field]
                content = config.content
                for key, value in override_dict.items():
                    parse(key).update(content, value)
                config._modify_json_file(content)
    
class StageRunCommandLines(PipelineStage):
    def __init__(self, task, cmds : List[str], alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._cmds = cmds

    def run(self):
        if isinstance(self._task.device, X64Device):
            for cmd in self._cmds:
                result = subprocess.run(cmd.split(' '), text=True, capture_output=True)
                if result.returncode != 0:
                    logger.error(f'[ERROR]: Command "{cmd}" run failed.')
        elif isinstance(self._task.device, ARM64Device):
            for cmd in self._cmds:
                self._task.device.run_command(cmd.split(' '))
        elif isinstance(self._task.device, AndroidDevice):
            for cmd in self._cmds:
                result = self._task.device.adb_shell(cmd.split(' '))
                if result.returncode != 0:
                    logger.error(f'[ERROR]: Command "{cmd}" run failed.')

# TODO 
class StageRunPythonScript(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

class StageVerifyLogCrash(PipelineStage):
    def __init__(self, task : Task, verify_key=None, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._verify_key = verify_key
    
    def run(self):
        log_file_path = self._stage_varing.log_file_path
        verifier = CrashVerifier(self._task, log_file_path)
        verify_result = verifier.verify()
        if self._verify_key is None:
            self._stage_varing.verify_result[VerifyKey.REPLAY_CRASH_TEST.value] = verify_result.value
        else:
            self._stage_varing.verify_result[self._verify_key] = verify_result.value

class StageVerifyGoldenImage(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        verifier = GoldenImageVerifier(self._task)
        verify_result = verifier.verify()
        self._stage_varing.verify_result[VerifyKey.GOLDEN_IMAGE_TEST.value] = verify_result.value

class StageVerifyGoldenCpp(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        verifier = CppGoldenVerifier(self._task)
        verify_result = verifier.verify()
        self._stage_varing.verify_result[VerifyKey.CPP_GOLDEN_TEST.value] = verify_result.value

class StageVerifyGoldenPage(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        verifier = PageGoldenVerifier(self._task)
        verify_result = verifier.verify()
        self._stage_varing.verify_result[VerifyKey.PAGE_GOLDEN_TEST.value] = verify_result.value

class StageVerifyGoldenResourceFootprint(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        verifier = ResourceFootprintVerifier(self._task)
        verify_result = verifier.verify()
        self._stage_varing.verify_result[VerifyKey.RESOURCE_FOOTPRINT_TEST.value] = verify_result.value

# TODO
class StageVerifyGraph(PipelineStage):
    def __init__(self, task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

class StageOperateLepusEnvironment(PipelineStage):
    def __init__(self, task : Task, manifest_path : str, operate : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._manifest_path = manifest_path
        self._lepus_lib_path = os.path.join(self._task.lepus_home.absolute_path, 'lib', self._task.platform.value)
        self._layer_manager = Singleton.instance(LayerEnvironmentManager)
        self._operate = operate
        
    def _check_lib_file(self):
        if not GenericFile(os.path.join(self._lepus_lib_path, 'libVkLayer_arm_lepus.so')).exist():
            logger.error(f'[ERROR] libVkLayer_arm_lepus.so does not exist under {self._lepus_lib_path}.')
            exit(1)
        if not GenericFile(os.path.join(self._lepus_lib_path, 'VkLayer_arm_lepus.json')).exist():
            logger.error(f'[ERROR] VkLayer_arm_lepus.json does not exist under {self._lepus_lib_path}.')
            exit(1)
        if not GenericFile(os.path.join(self._lepus_lib_path, 'liblepus_core.so')).exist():
            logger.error(f'[ERROR] liblepus_core.so does not exist under {self._lepus_lib_path}.')
            exit(1)

    def run(self):
        self._check_lib_file()
        if self._task.platform.value in [Platform.X64.value, Platform.X86.value]:
            if self._operate == "insert":
                self._layer_manager.insert_env_variable(self._task.device, 'LD_LIBRARY_PATH', self._lepus_lib_path)
                self._layer_manager.insert_env_variable(self._task.device, 'VK_LAYER_PATH', self._lepus_lib_path)
                self._layer_manager.insert_env_variable(self._task.device, 'LEPUS_PLUGIN_CONFIG_HOME', self._manifest_path)
                self._layer_manager.enable_trace_layer(self._task.device, self._task.platform, 'VK_LAYER_arm_lepus')
                logger.info("[INFO] Enable Lepus layer.") 
            elif self._operate == "clean":
                self._layer_manager.delete_env_variable(self._task.device, 'LD_LIBRARY_PATH', self._lepus_lib_path)
                self._layer_manager.clean_env_variable(self._task.device, 'VK_LAYER_PATH')
                self._layer_manager.clean_env_variable(self._task.device, 'LEPUS_PLUGIN_CONFIG_HOME')
                self._layer_manager.disable_all_layer(self._task.device, self._task.platform)
                logger.info("[INFO] Disable Lepus layer.")
        elif self._task.platform.value in [Platform.ARM64.value, Platform.ARM32.value]:
            if self._operate == "insert":
                self._layer_manager.insert_env_variable(self._task.device, 'LD_LIBRARY_PATH', self._manifest_path)
                self._layer_manager.insert_env_variable(self._task.device, 'VK_LAYER_PATH', self._manifest_path)
                self._layer_manager.insert_env_variable(self._task.device, 'LEPUS_PLUGIN_CONFIG_HOME', self._manifest_path)
                self._layer_manager.enable_trace_layer(self._task.device, self._task.platform, 'VK_LAYER_arm_lepus')
                logger.info("[INFO] Enable Lepus layer.") 
            elif self._operate == "clean":
                self._layer_manager.delete_env_variable(self._task.device, 'LD_LIBRARY_PATH', self._manifest_path)
                self._layer_manager.clean_env_variable(self._task.device, 'VK_LAYER_PATH')
                self._layer_manager.clean_env_variable(self._task.device, 'LEPUS_PLUGIN_CONFIG_HOME')
                self._layer_manager.disable_all_layer(self._task.device, self._task.platform)
                logger.info("[INFO] Disable Lepus layer.")
        elif self._task.platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            if self._operate == "insert":
                self._layer_manager.insert_prop(self._task.device, 'debug.lepus.plugin.config.home', self._manifest_path)
                self._layer_manager.enable_trace_layer(self._task.device, self._task.platform, 'VK_LAYER_arm_lepus')
                logger.info("[INFO] Enable Lepus layer.")
            elif self._operate == "clean":
                self._layer_manager.delete_settings(self._task.device, 'enable_gpu_debug_layers')
                self._layer_manager.delete_settings(self._task.device, 'gpu_debug_app')
                self._layer_manager.delete_settings(self._task.device, 'gpu_debug_layers')
                self._layer_manager.delete_settings(self._task.device, 'gpu_debug_layer_app')
                self._layer_manager.disable_all_layer(self._task.device, self._task.platform)
                self._layer_manager.delete_prop(self._task.device, 'debug.vulkan.layers')
                self._layer_manager.delete_prop(self._task.device,'debug.lepus.plugin.config.home')
                logger.info("[INFO] Disable Lepus layer.")
        else:
            logger.error(f'[ERROR] Platform {self._task.platform.value} do not support for operating lepus environment.')

class StageOperateLayerEnvironment(PipelineStage):
    def __init__(self, task : Task, layer_name : str, operate : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._layer_manager = Singleton.instance(LayerEnvironmentManager)
        self._layer_name = layer_name
        self._operate = operate
    
    def run(self):
        if self._operate == "insert":
            self._layer_manager.enable_trace_layer(self._task.device, self._task.platform, self._layer_name)
        elif self._operate == "clean":
            self._layer_manager.disable_all_layer(self._task.device, self._task.platform)

class StageOperateEnvironment(PipelineStage):
    def __init__(self, task : Task, key : str, value : str, operate : str, is_setting=False, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._layer_manager = Singleton.instance(LayerEnvironmentManager)
        self._key = key
        self._value = str(value).lower() if isinstance(value, bool) else str(value)
        self._operate = operate
        self._is_setting = is_setting

    def run(self):
        if self._task.platform.value in [Platform.ARM64.value, Platform.ARM32.value, Platform.X64.value, Platform.X64.value]:
            if self._operate == "insert":
                self._layer_manager.insert_env_variable(self._task.device, self._key, self._value)
            elif self._operate == "clean":
                if self._value:
                    self._layer_manager.delete_env_variable(self._task.device, self._key, self._value)
                else:
                    self._layer_manager.clean_env_variable(self._task.device, self._key)
        elif self._task.platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            if self._operate == "insert":
                if self._is_setting:
                    self._layer_manager.insert_settings(self._task.device, self._key, self._value)
                else:
                    self._layer_manager.insert_prop(self._task.device, self._key, self._value)
            elif self._operate == "clean":
                if self._is_setting:
                    self._layer_manager.delete_settings(self._task.device, self._key)
                else:
                    self._layer_manager.delete_prop(self._task.device, self._key)

class StageOperateLoadListEnvironment(PipelineStage):
    def __init__(self, task : Task, operate : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._layer_manager = Singleton.instance(LayerEnvironmentManager)
        self._operate = operate

    def run(self):
        if self._task.platform.value in [Platform.ARM64.value, Platform.ARM32.value, Platform.X64.value, Platform.X64.value]:
            load_list_key = "LEPUS_PLUGIN_LOAD_LIST"
            load_list_value = self.get_load_list()
            if self._operate == "insert":
                self._layer_manager.insert_env_variable(self._task.device, load_list_key, load_list_value)
            elif self._operate == "clean":
                self._layer_manager.clean_env_variable(self._task.device, load_list_key)
        elif self._task.platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            load_list_key = "debug.lepus.plugin.load.list"
            load_list_value = self.get_load_list()
            if self._operate == "insert":
                self._layer_manager.insert_prop(self._task.device, load_list_key, load_list_value)
            elif self._operate == "clean":
                self._layer_manager.delete_prop(self._task.device, load_list_key)
    
    def get_load_list(self) -> str:
        return ":".join([plugin.get_plugin_name() for plugin in self._task.get_plugins()])

class StageOperateCustomEnvironment(PipelineStage):
    def __init__(self, task : Task, operate : str, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._operate = operate
        self._layer_manager = Singleton.instance(LayerEnvironmentManager)

    def run(self):
        if isinstance(self._task.device, AndroidDevice):
            for plugin in self._task.get_plugins():
                app_env_dict = self._task.get_run_info_dict()[plugin].get_app_env_dict()
                if self._operate == "insert":
                    for key, value in app_env_dict.items():
                        self._layer_manager.insert_prop(self._task.device, key, value)
                elif self._operate == "clean":
                    for key, value in app_env_dict.items():
                        self._layer_manager.delete_prop(self._task.device, key)
        elif isinstance(self._task.device, X64Device) or isinstance(self._task.device, ARM64Device):
            for plugin in self._task.get_plugins():
                app_env_dict = self._task.get_run_info_dict()[plugin].get_app_env_dict()
                if self._operate == "insert":
                    for key, value in app_env_dict.items():
                        self._layer_manager.insert_env_variable(self._task.device, key, value)
                elif self._operate == "clean":
                    for key, value in app_env_dict.items():
                        self._layer_manager.delete_env_variable(self._task.device, key, value)

class StageOptimizeGFXRTrace(PipelineStage):
    def __init__(self, task : Task, trace_file_path : str, output_file_path : str, variable_resolve_func=None):
        super().__init__(task, variable_resolve_func=variable_resolve_func)
        self._trace_file_path = trace_file_path
        self._output_file_path = output_file_path
    
    def run(self):
        log_file = LogFile(self._stage_varing.log_file_path)
        if isinstance(self._task, TraceReplayTask):
            if self._task.content.type.value == FileType.GFXR.value:
                if self.is_slice():
                    self.optimize_slice(log_file)
                else:
                    if self._task.content.is_rq_or_rtp():
                        logger.info(f"[INFO] Start to optimize the content {self._task.content.content_name}.")
                        gfxr_optimize_app = GenericFile(os.path.join(self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value], "tools", "gfxrecon-optimize"))
                        executor = AppExecutorLinux(self._task.device, log_file, gfxr_optimize_app)
                        executor.run_app(f"{self._trace_file_path} {self._output_file_path}")
                        if executor.run_result != 'pass':
                            shutil.move(self._trace_file_path, self._output_file_path)
                        logger.info(f"[INFO] Optimization for the content {self._task.content.content_name} finished.")
                    else:
                        shutil.move(self._trace_file_path, self._output_file_path)
                        logger.info(f"[INFO] Skip the optimization stage for content {self._task.content.content_name}.")
            else:
                logger.warning("[WARNING] Optimize trace file only support for gfxr trace file.")
        else:
            logger.warning("[WARNING] Optimize trace file only support for trace replay task.")

    def optimize_slice(self, log_file):
        """Static resource analyzer for slice optimization."""
        em : EnvironmentManagerLinux = EnvironmentManagerLinux.instance(EnvironmentManagerLinux)
        hostname = subprocess.run(['hostname'], capture_output=True, text=True, shell=False).stdout.strip()
        x64_device = X64Device(hostname=hostname)

        workspace_path = self._task.workspace.absolute_path
        lepus_home = self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value]

        # Set up CoreAnalyzer manifest and config in the workspace so that
        # LEPUS_PLUGIN_CONFIG_HOME can be pointed here.  The manifest is copied
        # from the release directory; the config is written inline to enable
        # command_dependency_chain and direct its output to the workspace.
        ca_manifest_src = os.path.join(lepus_home, "config", "lepus_plugin_core_analyzer_manifest.json")
        ca_manifest_dst = os.path.join(workspace_path, "lepus_plugin_core_analyzer_manifest.json")
        if not os.path.exists(ca_manifest_dst):
            shutil.copy2(ca_manifest_src, ca_manifest_dst)
        ca_config = {
            "target_frames": [0, 1],
            "command_dependency_chain": {
                "enabled": True,
                "output_entry_path": workspace_path,
                "json_file_name": "cmd_buf_objects.json"
            }
        }
        ca_config_path = os.path.join(workspace_path, "config_core_analyzer.json")
        with open(ca_config_path, 'w') as f:
            json.dump(ca_config, f, indent=4)

        em.insert_env_variable(x64_device, "LEPUS_PLUGIN_LOAD_LIST", "CoreAnalyzer")
        em.insert_env_variable(x64_device, "LD_LIBRARY_PATH", os.path.join(lepus_home, "lib", "x64"))
        em.insert_env_variable(x64_device, "LEPUS_PLUGIN_CONFIG_HOME", workspace_path)

        static_analyzer_app = GenericFile(os.path.join(lepus_home, "bin", "x64", "lepus_static_analyzer"))
        executor = AppExecutorLinux(x64_device, log_file, static_analyzer_app)
        executor.run_app(f"-i {workspace_path}/slice.gfxr")

        em.clean_env_variable(x64_device, "LEPUS_PLUGIN_LOAD_LIST")
        em.clean_env_variable(x64_device, "LEPUS_PLUGIN_CONFIG_HOME")
        em.clean_env_variable(x64_device, "LD_LIBRARY_PATH")
        # set result json path to env var
        objects_json = f"{workspace_path}/cmd_buf_objects.json"
        em.insert_env_variable(x64_device, "OBJECTS_LIST", objects_json)

        gfxr_optimize_app = GenericFile(os.path.join(self._task.env_config.content[ConfigKey.LEPUS_HOME_ENTRY.value], "tools", "gfxrecon-optimize"))
        executor = AppExecutorLinux(x64_device, log_file, gfxr_optimize_app)

        tlas_list = []
        with open(objects_json, 'r') as f:
            objects_list = json.load(f)
            tlas_list = objects_list.get("TLAS", [])
        if not tlas_list:
            executor.run_app(f"--vk-remove-rt {self._trace_file_path} {self._output_file_path}")
        else:
            executor.run_app(f"{self._trace_file_path} {self._output_file_path}")
        if executor.run_result != 'pass':
            shutil.move(self._trace_file_path, self._output_file_path)

        em.clean_env_variable(device=x64_device, key="OBJECTS_LIST")
        logger.info(f"[INFO] Optimization for the slice of the content {self._task.content.content_name} finished.")

    def is_slice(self) -> bool:
        return "slice.gfxr" in self._trace_file_path

class StageCopyGoldenFiles(PipelineStage):
    def __init__(self, task, execution_mode : str, relative_path : str, src_patterns : List[str], dst_patterns : List[str], alias : str = None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._file_modules = ["file_ops.file_generator", "file_ops.graph_generator"]
        self._execution_mode = execution_mode
        self._relative_path = relative_path
        self._src_patterns = src_patterns
        self._dst_patterns = dst_patterns
    
    def run(self):
        verify_entry = GoldenFileManager.instance(GoldenFileManager).get_verify_entry_path(self._task.device, self._task.platform, self._execution_mode, self._task.content.content_name)
        verify_entry = verify_entry.openin(str(self._relative_path))
        src_bundle = FileBundle(verify_entry, self._src_patterns)
        dst_bundle = self._task.file_bundle
        generator = GoldenCopyGenerator(src_bundle, self._dst_patterns, dst_bundle, self._src_patterns)
        logger.info(f"[INFO] Start to copy golden files to {dst_bundle.get_bundle_entry().absolute_path}.")
        generator.generate()
        generator.pack()

class StageGenerateFiles(PipelineStage):
    def __init__(self, task, file_generator_cls : str, modify_kwargs : Dict = {}, alias : str = None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._file_modules = ["file_ops.file_generator", "file_ops.graph_generator"]
        self._file_generator_cls = file_generator_cls
        self._modify_kwargs = modify_kwargs
        
    def run(self):
        generator_cls = None
        for module_name in self._file_modules:
            try:
                module = importlib.import_module(module_name)
            except ModuleNotFoundError:
                logger.error(f"[ERROR] Module {module_name} can not be found.")
                exit(1)
            generator_cls = getattr(module, self._file_generator_cls, None)
            if generator_cls:
                break
        if generator_cls is None:
            logger.error(f"[ERROR] File Generator {self._file_generator_cls} can not be found.")
            exit(1)
        init_kwargs = {
            "src_bundle" : self._task.file_bundle,
            "dst_patterns" : [],
            "dst_bundle" : self._task.file_bundle
        }
        init_kwargs.update(self._modify_kwargs)
        generator = generator_cls(**init_kwargs)
        logger.info(f"[INFO] Start to generate graph with generator {self._file_generator_cls}.")
        generator.generate()
        generator.pack()

class StageGenerateFilesToReport(PipelineStage):
    def __init__(self, task, file_generator_cls : str, modify_kwargs : Dict = {}, alias : str = None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._file_modules = ["file_ops.file_generator", "file_ops.graph_generator"]
        self._file_generator_cls = file_generator_cls
        self._modify_kwargs = modify_kwargs
        
    def run(self):
        generator_cls = None
        for module_name in self._file_modules:
            try:
                module = importlib.import_module(module_name)
            except ModuleNotFoundError:
                logger.error(f"[ERROR] Module {module_name} can not be found.")
                exit(1)
            generator_cls = getattr(module, self._file_generator_cls, None)
            if generator_cls:
                break
        if generator_cls is None:
            logger.error(f"[ERROR] File Generator {self._file_generator_cls} can not be found.")
            exit(1)
        init_kwargs = {
            "src_bundle" : self._task.file_bundle,
            "dst_patterns" : [],
            "dst_bundle" : self._task.report_bundle
        }
        init_kwargs.update(self._modify_kwargs)
        generator = generator_cls(**init_kwargs)
        for key, value in self._modify_kwargs.items():
            setattr(generator, key, value)
        logger.info(f"[INFO] Start to generate graph with generator {self._file_generator_cls}.")
        generator.generate()
        generator.pack()

class StageInitFileBundle(PipelineStage):
    def __init__(self, task, exit=True, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._exit = exit

    def run(self):
        for plugin in self._task.get_plugins():
            for pattern, priority in plugin.get_replay_output_patterns(self._task.get_run_info_dict()[plugin]).items():
                verbosity = True if priority in [FilePriority.REQUIRED, FilePriority.WARNING] else False
                self._task.file_bundle.add_files(pattern, verbosity=verbosity)
                if priority == FilePriority.REQUIRED and not self._task.file_bundle.get_files(pattern):
                    if self._exit:
                        logger.error(f"[ERROR] The required files {pattern.pattern} not be found in directory {self._task.file_bundle.get_bundle_entry().absolute_path}.")
                        exit(1)

class StageInitReport(PipelineStage):
    def __init__(self, task: Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

    def run(self):
        hugo_entry = self._task.workspace.openin(HUGO_DIR_NAME)
        hugo_entry.create()

        if not self._task.report_bundle:
            self._task.report_bundle = FileBundle(hugo_entry, [])
        if not self._stage_varing.report_controller:
            self._stage_varing.report_controller = HugoController(hugo_entry.absolute_path)

class StageInitTestFarmReport(PipelineStage):
    def __init__(self, task: Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

    def run(self):
        test_report_path = os.path.join(FileManager.instance(FileManager).get_output_entry_path(), HUGO_DIR_NAME)
        if not self._task.report_bundle:
            hugo_entry_path = HugoFilePattern.STATIC_FILES.value.fill([test_report_path + "/", self._task.get_hashed_task_name()])
            hugo_entry = Directory(hugo_entry_path)
            self._task.report_bundle = FileBundle(hugo_entry, [])

class StageGenerateRenderpassReport(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        if not self._stage_varing.rp_result_data_parser:
            logger.info("[INFO] No renderpass result data parser found, skip generating renderpass report.")
            return

        renderpass_report_generator = RenderpassReportGenerator(
            rp_result_data_parser=self._stage_varing.rp_result_data_parser,
            debug_marker_parser=self._stage_varing.debug_marker_parser,
            footprint_parser=self._stage_varing.footprint_parser,
            hugo_entry=self._task.workspace.openin(HUGO_DIR_NAME),
            file_bundle=self._task.report_bundle
        )
        pass_pages = renderpass_report_generator.generate_renderpass_pages()
        self._stage_varing.report_controller.save_pages(pass_pages)
        renderpass_report_generator.generate_slice_config_files(self._task.content.type.value)

        sidebar_color_css = renderpass_report_generator.generate_sidebar_color_css()
        self._stage_varing.report_controller.append_custom_css_to_theme(sidebar_color_css)

class StageGenerateDebugMarkerReport(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        debug_marker_files = self._task.file_bundle.get_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value)
        if not debug_marker_files:
            logger.info("[INFO] No debug marker file found, skip generating debug marker report.")
            return
        debug_marker_report_generator = DebugMarkerReportGenerator(
            debug_marker_parser=self._stage_varing.debug_marker_parser,
            rp_result_data_parser=self._stage_varing.rp_result_data_parser
        )
        page = debug_marker_report_generator.generate_debug_marker_page()
        if page:
            self._stage_varing.report_controller.save_pages([page])

class StageInitCoreAnalyzerReportParsers(PipelineStage):
    def __init__(self, task : Task, rp_parser : bool, footprint_parser: bool, debug_marker_parser: bool, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
        self._rp_parser = rp_parser
        self._footprint_parser = footprint_parser
        self._debug_marker_parser = debug_marker_parser
    
    def run(self):
        if self._footprint_parser:
            self._stage_varing.footprint_parser = ResourceFootprintParser(
                json_file=self._task.report_bundle.get_files(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value)[0],
                anchor_func=FootprintPaths.anchor
            )
        if self._rp_parser:
            self._stage_varing.rp_result_data_parser = RpResultDataParser(
                file_bundle=self._task.file_bundle,
                ai=self._task.ai
            )
        
        if self._debug_marker_parser and self._task.file_bundle.has_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value):
            self._stage_varing.debug_marker_parser = DebugMarkerParser(
                file_bundle=self._task.file_bundle,
            )

class StageGenerateResourceFootprintReport(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        if not self._stage_varing.footprint_parser:
            logger.info("[INFO] No resource footprint parser found, skip generating resource footprint report.")
            return

        resource_footprint_report_generator = ResourceFootprintReportGenerator(self._stage_varing.footprint_parser, self._stage_varing.rp_result_data_parser)
        pages = resource_footprint_report_generator.generate_resource_footprint_pages()
        self._stage_varing.report_controller.save_pages(pages)


class StageGenerateMemoryProfilerReport(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        json_file = self._task.report_bundle.get_files(MemoryProfilerHugoFilePattern.MEMORY_FOOTPRINT_LINK.value)[0]
        memory_profiler_report_generator = MemoryReportGenerator(
            memory_parser=MemoryParser(
                json_file=json_file,
            ),
            file_bundle=self._task.report_bundle
        )
        pages = memory_profiler_report_generator.generate_memory_profiler_pages()
        self._stage_varing.report_controller.save_pages(pages)

class StageGenerateHomePage(PipelineStage):
    def __init__(self, task : Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)
    
    def run(self):
        home_page_generator = HomePageGenerator(
            self._task.file_bundle
        )
        home_page = home_page_generator.generate_home_page()
        self._stage_varing.report_controller.save_page_block(home_page)


class StageMergeDebugMarkerObjectNames(PipelineStage):
    def __init__(self, task: Task, alias=None, variable_resolve_func=None):
        super().__init__(task, alias, variable_resolve_func)

        self.excluded_patterns = {
            CoreAnalyzerFilePattern.DEBUG_MARKER.value,
            CoreAnalyzerFilePattern.CMD_BUF_OBJECTS.value,
            FilePattern("*config_*.json"),
            FilePattern("*manifest_*.json")
        }

    def run(self):
        debug_marker_files = self._task.file_bundle.get_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value)
        if not debug_marker_files:
            logger.debug("[DEBUG] debug_marker.json not present; skipping merge stage.")
            return
        debug_marker_file = debug_marker_files[0]
        if not isinstance(debug_marker_file, JsonFile):
            logger.warning("[WARNING] debug_marker file is not a JsonFile instance; skipping.")
            return
        objects_section = debug_marker_file.content.get("objects", {}) if isinstance(debug_marker_file.content, dict) else {}
        if not isinstance(objects_section, dict):
            logger.warning("[WARNING] debug_marker.json 'objects' section malformed; skipping.")
            return
        uid_to_name = {}
        for uid, meta in objects_section.items():
            if isinstance(meta, dict):
                name = meta.get("name")
                if isinstance(name, str):
                    uid_to_name[uid] = name
        if not uid_to_name:
            logger.debug("[DEBUG] No UID->name mappings extracted; skipping merge stage.")
            return

        json_output_files = [] 
        for plugin in self._task.get_plugins():
            for pattern, priority in plugin.get_replay_output_patterns(self._task.get_run_info_dict()[plugin]).items():
                output_files = self._task.file_bundle.get_files(pattern)
                for output_file in output_files:
                    if pattern in self.excluded_patterns:
                        continue
                    if isinstance(output_file, JsonFile) and isinstance(output_file.content, (dict, list)):
                        json_output_files.append(output_file)

        total_key_replacements = 0
        total_value_replacements = 0
        processed_files = 0

        for json_file in json_output_files:
            original_content = json_file.content

            def transform(obj):
                nonlocal total_key_replacements, total_value_replacements
                if isinstance(obj, dict):
                    new_dict = {}
                    for k, v in obj.items():
                        new_key = k
                        if k in uid_to_name:
                            new_key = f"{k} ({uid_to_name[k]})"
                            total_key_replacements += 1
                        new_dict[new_key] = transform(v)
                    return new_dict
                elif isinstance(obj, list):
                    return [transform(item) for item in obj]
                elif isinstance(obj, str):
                    if obj in uid_to_name:
                        total_value_replacements += 1
                        return f"{obj} ({uid_to_name[obj]})"
                    return obj
                else:
                    return obj

            merged_content = transform(original_content)

            full_path = json_file.absolute_path
            # Skip writing if no changes were made after transform
            if merged_content == original_content:
                logger.debug(f"[DEBUG] No UID replacements for file {json_file.get_file_name()}; skip writing.")
                continue

            try:
                json_file._modify_json_file(merged_content)
                processed_files += 1
                logger.info(f"[INFO] Merged rp_graph file written: {full_path}")
            except Exception as e:
                logger.warning(f"[WARNING] Failed to write merged file {full_path}: {e}")

        logger.info(
            f"[INFO] StageMergeDebugMarkerObjectNames summary: files_processed={processed_files}, key_replacements={total_key_replacements}, value_replacements={total_value_replacements}"
        )
