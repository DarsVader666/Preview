import copy
import time
import uuid
import paramiko
import re
import traceback
from enum import Enum
from scp import SCPClient
from util.basic_utils import *
from file_ops.file import *
from task.task import *
from util.run_record_writer import MetadataWriter

class DeviceStatus(Enum):
    IDLE = 1
    RUNNING = 2
    DONE = 3
    CHARGING = 4
    ERROR = 5

class TaskPacket:
    def __init__(self, task, pipeline, lock, task_deque, task_outputs):
        self.task = task
        self.pipeline = pipeline
        self.lock = lock
        self.task_deque = task_deque
        self.task_outputs = task_outputs

class ResultPacket:
    def __init__(self, task : Task, stage_varing : "StageVaring"):
        self.run_info_dict = task.get_run_info_dict()
        self.workspace = task.workspace
        if stage_varing:
            self.all_log_file_paths = stage_varing.all_log_file_paths
            self.page_url = stage_varing.page_url
        self.verify_result = stage_varing.verify_result if stage_varing else {VerifyKey.SERVICE_CRASH_TEST.value : VerifyResult.FAIL.value}
        if isinstance(task, VulkanAppTask):
            self.vulkan_app = task.vulkan_app
        if isinstance(task, TraceReplayTask):
            self.content = task.content
            self.content_name = task.content.content_name
        elif isinstance(task, VulkanAppTask):
            self.content_name = task.vulkan_app.absolute_path

        self.task = task
        self.file_bundle = task.file_bundle
        self.report_bundle = task.report_bundle
        self.controller = stage_varing.report_controller if stage_varing else None
        self.rp_graph_data_parser = stage_varing.rp_result_data_parser  if stage_varing else None
        self.footprint_parser = stage_varing.footprint_parser  if stage_varing else None
        self.debug_marker_parser = stage_varing.debug_marker_parser if stage_varing else None
 
    def print(self):
        if self.verify_result:
            logger_center(f'Task Verify Results:')
            for key, value in self.verify_result.items():
                logger_center(f'{key.replace("_", " ").capitalize()} : {self.verify_result[key]}')
    
    def get_plugin_instance(self, plugin_name : str):
        for plugin, run_info in self.run_info_dict.items():
            if plugin.get_plugin_name() == plugin_name:
                return run_info
        return None

    @classmethod
    def create_merged(cls, static_rp: "ResultPacket", layer_rp: "ResultPacket",
                      merged_dir: Directory,
                      merged_controller) -> "ResultPacket":
        """Construct a ResultPacket that represents a merged static + layer result.

        The merged packet reuses most attributes from *static_rp*, overriding:
        - ``task.execution_mode`` → "merged" (shallow-copied task, original untouched)
        - ``workspace``           → merged output directory
        - ``controller``          → HugoController wrapping the merged Hugo project

        Device info is not shown in the Home Overview for merged mode; this is
        handled by OverviewProvider which treats "merged" the same as "static_analyzer".
        The snapshot source attribution is rendered in the renderpass frame table
        by ``RenderpassReportGenerator`` via ``snapshot_source_info``.

        Args:
            static_rp:         ResultPacket from the static_analyzer run.
            layer_rp:          ResultPacket from the layer run.
            merged_dir:        Directory allocated for the merged output.
            merged_controller: HugoController (static_open) for merged Hugo project.

        Returns:
            A new ResultPacket instance — not a subclass, same type as inputs.
        """
        instance = cls.__new__(cls)

        # Copy most attributes from static_rp
        for attr in ("run_info_dict", "verify_result", "all_log_file_paths",
                     "page_url", "content", "content_name",
                     "footprint_parser", "debug_marker_parser"):
            if hasattr(static_rp, attr):
                setattr(instance, attr, getattr(static_rp, attr))

        # Shallow-copy the static task; mark execution_mode as "merged" so
        # the Running Method column shows the correct label.
        # Device info is hidden in merged mode by OverviewProvider (same as static mode).
        merged_task = copy.copy(static_rp.task)
        merged_task.execution_mode = "merged"
        instance.task = merged_task

        # Fallback file_bundle from static (home-page generation uses report_bundle)
        instance.file_bundle = static_rp.file_bundle
        instance.workspace = merged_dir
        instance.report_bundle = None   # set by caller
        instance.rp_graph_data_parser = None  # set by caller
        instance.controller = merged_controller

        return instance
    
class Device:
    def __init__(self, app_envs: Dict[str, str] = None):
        self.device_status = DeviceStatus.IDLE
        self.result_packet = None
        self.supports_rtp = False
        # Unified device information fields (shared across all subclasses)
        self._name = None                   # Device name/model (lazy-loaded)
        self._gpu = None                    # GPU model (lazy-loaded)
        self._ddk = None                    # DDK version (lazy-loaded)
        self._app_env: Dict[str, str] = {} # Application environment variables (shared across all subclasses)
        self._all_info_queried = False      # Flag: whether device info has been queried once
        
        # Initialize app_env from app_envs parameter by calling insert_env for consistency
        if app_envs:
            for key, value in app_envs.items():
                self.insert_env(key, value)

    def run_task(self, task_packet : TaskPacket):
        pass

    def get_unique_id(self) -> str:
        id = uuid.uuid1(clock_seq=int(time.time() * 1000000))
        return f"generic_device@{id}"
    
    def _query_device_info(self) -> None:
        """
        Query device information and cache results in self._name, self._gpu, self._ddk.
        Should be overridden by subclasses.
        Default: set all to "(N/A)".
        """
        if self._all_info_queried:
            return
        
        self._name = "(N/A)"
        self._gpu = "(N/A)"
        self._ddk = "(N/A)"
        self._all_info_queried = True
    
    def get_device_name(self) -> str:
        """Get device name, query if not cached (None)."""
        if self._name is None:
            self._query_device_info()
        return self._name if self._name else "(N/A)"
    
    def get_gpu_model(self) -> str:
        """Get GPU model, query if not cached (None)."""
        if self._gpu is None:
            self._query_device_info()
        return self._gpu if self._gpu else "(N/A)"
    
    def get_ddk_version(self) -> str:
        """Get DDK version, query if not cached (None)."""
        if self._ddk is None:
            self._query_device_info()
        return self._ddk if self._ddk else "(N/A)"
    
    def insert_env(self, key: str, value: str) -> None:
        """Insert or append an application environment variable."""
        if key in self._app_env:
            self._app_env[key] = f"{self._app_env[key]}:{value}"
        else:
            self._app_env[key] = value
    
    def clean_env(self, key: str, value: str = None) -> None:
        """Remove an environment variable, or remove one occurrence of a specific value from a colon-separated list."""
        if key not in self._app_env:
            return
        if value is None:
            del self._app_env[key]
        else:
            parts = self._app_env[key].split(':')
            if value in parts:
                parts.remove(value)
            if parts:
                self._app_env[key] = ':'.join(parts)
            else:
                del self._app_env[key]
    
    def get_app_env(self, key: str = None) -> str | Dict[str, str]:
        """Get an environment variable by key, or return all app environment variables if key is None."""
        if key:
            return self._app_env.get(key, "")
        return self._app_env
    
class LinuxDevice(Device):
    def __init__(self, hostname: str, app_envs: Dict[str, str] = None):
        super().__init__(app_envs)
        self.hostname = hostname

    def run_command(self, command : List[str], verbosity=True):
        command_str = shlex.join(command)
        result = subprocess.run(command_str, capture_output=True, text=True, shell=False)
        if verbosity:
            logger.info(f'[COMMAND]: {command_str}')
        return result

    def run_task(self, task_packet : TaskPacket):
        try:
            self.device_status = DeviceStatus.RUNNING
            stage_varing = task_packet.pipeline.run()
            logger_center(f"Task running successfully")
            logger_center(f"Task Plugin : {' + '.join([plugin.get_plugin_name() for plugin in task_packet.task.get_plugins()])}")
            logger_center(f"Task Name : {task_packet.task.get_name()}")
            result_packet = ResultPacket(task_packet.task, stage_varing)
            result_packet.print()
            new_tasks = task_packet.task.next_task.create(result_packet) if task_packet.task.next_task is not None else []
            with task_packet.lock:
                for new_task in new_tasks:
                    task_packet.task_deque.append(new_task)
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            self.device_status = DeviceStatus.IDLE
        except (Exception, SystemExit) as e:
            self.device_status = DeviceStatus.IDLE
            result_packet = ResultPacket(task_packet.task, None)
            result_packet.print()
            format_exc = traceback.format_exc()
            result_packet.exception = e
            result_packet.format_exc = format_exc
            with task_packet.lock:
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            logger.error(f"[ERROR] Error happened while running task. Exception {e}.")
            logger.error(f"[ERROR] Error information {format_exc}.")
            return
        
    def get_unique_id(self):
        return f'linux_device@{self.hostname}'
    
    def _query_device_info(self) -> None:
        """Query GPU information from local Linux system."""
        if self._all_info_queried:
            return
        
        self._name = self.hostname if self.hostname else "(N/A)"
        try:
            # Query GPU from local system
            gpu = self._query_gpu_local()
            self._gpu = gpu if gpu else "(N/A)"
        except Exception as e:
            logger.debug(f"[DEBUG] GPU query failed: {e}")
            self._gpu = "(N/A)"
        
        # Linux systems typically do not have DDK concept
        self._ddk = "(N/A)"
        self._all_info_queried = True
    
    def _query_gpu_local(self) -> str:
        """Query GPU information. Override in subclasses. Return GPU model string or None."""
        return None

# Local X64 device
class X64Device(LinuxDevice):
    def __init__(self, hostname: str, app_envs: Dict[str, str] = None):
        super().__init__(hostname, app_envs)
    
    def _query_gpu_local(self) -> str:
        """Query GPU from local X64 machine using universal methods (lspci, glxinfo, vulkaninfo)."""
        try:
            # Method 1: Use lspci to list all PCI devices (most universal)
            result = subprocess.run(['lspci'], capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    # Look for VGA or 3D graphics controller entries
                    if 'VGA' in line or '3D' in line:
                        logger.debug(f"[DEBUG] X64 lspci line found: {line}")
                        # Use regex to extract GPU information more flexibly
                        # Format examples:
                        # "00:02.0 VGA compatible controller: Intel Corporation CometLake-S GT2 [UHD Graphics 630] (rev 05)"
                        # "01:00.0 3D controller: NVIDIA Corporation GA102 [GeForce RTX 3080 Ti]"
                        
                        # Extract everything after the device class description
                        match = re.search(r':\s*(.+?)(?:\s*\(rev\s+\w+\))?$', line)
                        if match:
                            gpu_info = match.group(1).strip()
                            logger.debug(f"[DEBUG] X64 GPU detected via lspci: {gpu_info}")
                            return gpu_info
                        
                        # Fallback: if regex doesn't match, try to extract after last colon
                        if ':' in line:
                            gpu_info = line.split(':')[-1].strip()
                            logger.debug(f"[DEBUG] X64 GPU detected via lspci (fallback): {gpu_info}")
                            return gpu_info
            
            # Method 2: Use glxinfo for OpenGL GPU information (if available)
            result = subprocess.run(['glxinfo'], capture_output=True, text=True, timeout=10, shell=False)
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    if 'OpenGL renderer' in line.lower():
                        logger.debug(f"[DEBUG] X64 glxinfo line found: {line}")
                        # Extract GPU name using regex
                        # Format: "OpenGL renderer string: GPU_NAME"
                        match = re.search(r':\s*(.+?)$', line)
                        if match:
                            gpu_info = match.group(1).strip()
                            logger.debug(f"[DEBUG] X64 GPU detected via glxinfo: {gpu_info}")
                            return gpu_info
            
            # Method 3: Use vulkaninfo for Vulkan GPU information (if available)
            result = subprocess.run(['vulkaninfo'], capture_output=True, text=True, timeout=10, shell=False)
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    if 'deviceName' in line:
                        logger.debug(f"[DEBUG] X64 vulkaninfo line found: {line}")
                        # Extract GPU name using regex
                        # Format: "deviceName = GPU_NAME" or variations
                        match = re.search(r'=\s*(.+?)$', line)
                        if match:
                            gpu_info = match.group(1).strip()
                            logger.debug(f"[DEBUG] X64 GPU detected via vulkaninfo: {gpu_info}")
                            return gpu_info
        
        except subprocess.TimeoutExpired as e:
            logger.debug(f"[DEBUG] X64 GPU query timeout (>10s): {e}")
        except FileNotFoundError as e:
            logger.debug(f"[DEBUG] X64 GPU query command not found: {e}")
        except Exception as e:
            logger.debug(f"[DEBUG] X64 GPU query failed with exception: {e}")
            logger.debug(f"[DEBUG] Traceback: {traceback.format_exc()}")
        
        logger.debug(f"[DEBUG] X64 GPU query returned None")
        return None
    
    def get_unique_id(self):
        return f'x64_device@{self.hostname}'
    
# Remote ARM64 FPGA device
class ARM64Device(LinuxDevice):
    def __init__(self, hostname: str, username: str, password: str, workspace: Directory, app_envs: Dict[str, str] = None):
        super().__init__(hostname, app_envs)
        self.workspace = workspace
        self.password = password
        self.username = username
        self.client = self._connect(hostname, username, password)

    def _query_device_info(self) -> None:
        """Query ARM64 device information (name, GPU, DDK) via SSH vulkaninfo."""
        if self._all_info_queried:
            return
        
        try:
            # Set device name
            self._name = self.hostname if self.hostname else "(N/A)"
            logger.info(f"[INFO] ARM64 Device Name: {self._name}")
            
            # Build environment variables for command line (one-liner injection, no export)
            env_vars = []
            for key, value in self._app_env.items():
                env_vars.append(f"{key}={value}")
            
            # Prefix environment variables directly on command line
            # Example: LD_LIBRARY_PATH=/path/to/lib vulkaninfo
            env_prefix = " ".join(env_vars) + " " if env_vars else ""
            
            # Query vulkaninfo and extract GPU name and DDK version
            cmd = f"{env_prefix}vulkaninfo 2>/dev/null | grep -E 'deviceName|driverVersion'"
            logger.info(f"[INFO] ARM64 executing command: {cmd}")
            
            stdin, stdout, stderr = self.client.exec_command(cmd)
            output = stdout.read().decode().strip()
            stderr_output = stderr.read().decode().strip()
            
            if output:
                # Parse GPU name: extract value from "deviceName        = Mali-LMAX"
                gpu_match = re.search(r'deviceName\s*=\s*(.+?)(?:\n|$)', output)
                if gpu_match:
                    self._gpu = gpu_match.group(1).strip()
                else:
                    self._gpu = "(N/A)"
                    logger.warning(f"[WARNING] ARM64 GPU regex not matched. Output: {output}")
                
                # Parse DDK version: extract value from "driverVersion     = 56.0.0 (234881024)"
                ddk_match = re.search(r'driverVersion\s*=\s*(.+?)(?:\n|$)', output)
                if ddk_match:
                    self._ddk = ddk_match.group(1).strip()
                else:
                    self._ddk = "(N/A)"
                    logger.warning(f"[WARNING] ARM64 DDK regex not matched. Output: {output}")
                
                logger.info(f"[INFO] ARM64 Device: name={self._name}, GPU={self._gpu}, DDK={self._ddk}")
            else:
                self._gpu = "(N/A)"
                self._ddk = "(N/A)"
                logger.warning(f"[WARNING] ARM64 vulkaninfo returned empty output")
        
        except Exception as e:
            logger.error(f"[ERROR] Failed to query ARM64 device {self.hostname}: {e}")
            logger.error(f"[ERROR] Traceback: {traceback.format_exc()}")
            self._gpu = "(N/A)"
            self._ddk = "(N/A)"
        
        finally:
            self._all_info_queried = True

    def run_task(self, task_packet : TaskPacket):
        try:
            self.device_status = DeviceStatus.RUNNING
            stage_varing = task_packet.pipeline.run()
            logger_center(f"Task running successfully")
            logger_center(f"Task Plugin : {' + '.join([plugin.get_plugin_name() for plugin in task_packet.task.get_plugins()])}")
            logger_center(f"Task Name : {task_packet.task.get_name()}")
            result_packet = ResultPacket(task_packet.task, stage_varing)
            result_packet.print()
            new_tasks = task_packet.task.next_task.create(result_packet) if task_packet.task.next_task is not None else []
            with task_packet.lock:
                for new_task in new_tasks:
                    task_packet.task_deque.append(new_task)
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            self.device_status = DeviceStatus.IDLE
        except (Exception, SystemExit) as e:
            self.device_status = DeviceStatus.IDLE
            result_packet = ResultPacket(task_packet.task, None)
            result_packet.print()
            format_exc = traceback.format_exc()
            result_packet.exception = e
            result_packet.format_exc = format_exc
            with task_packet.lock:
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            logger.error(f"[ERROR] Error happened while running task. Exception {e}.")
            logger.error(f"[ERROR] Error information {format_exc}.")
            return
    
    def _query_gpu_local(self) -> str:
        """Query GPU from remote ARM64 device via SSH using vulkaninfo or lspci."""
        try:
            if not self.client:
                return None
            
            # Build environment export commands if app_env exists
            env_exports = []
            for key, value in self._app_env.items():
                env_exports.append(f"export {key}={value}")
            env_prefix = " && ".join(env_exports) + " && " if env_exports else ""
            
            # Try vulkaninfo (supports both ARM and Qualcomm GPUs)
            cmd_vulkaninfo = f"{env_prefix}vulkaninfo 2>/dev/null | grep -E 'GPU|Device|Qualcomm' | head -3"
            stdin, stdout, stderr = self.client.exec_command(cmd_vulkaninfo)
            result = stdout.read().decode().strip()
            return result if result else None
        except Exception as e:
            logger.debug(f"[DEBUG] ARM64 GPU query failed: {e}")
            return None
    
    def get_unique_id(self):
        return f'arm_device@{self.hostname}'
    
    def clean_workspace(self):
        self.remove_directory(self.workspace.absolute_path)
    
    def run_command(self, command : List[str], verbosity=True, read_immediately=True):
        command_str = ' '.join(command)
        if verbosity:
            logger.info(f'[COMMAND]: {command_str}')
        stdin, stdout, stderr = self.client.exec_command(command_str)
        if read_immediately:
            return {"stdout" : stdout.read().decode(), "stderr" : stderr.read().decode()}
        return {"stdout" : stdout, "stderr" : stderr}

    def run_command_with_env(self, command : List[str], verbosity=True, read_immediately=True):
        command_str = ' '.join(command)
        env_command = []
        for key, value in self._app_env.items():
            export_str = f"export {key}={value}"
            if verbosity:
                logger.info(f'[COMMAND]: {export_str}')
            env_command.append(export_str)
        if verbosity:
            logger.info(f'[COMMAND]: {command_str}')
        env_command.append(command_str)
        env_command_str = ' && '.join(env_command)
        result = self.run_command([env_command_str], verbosity=False, read_immediately=read_immediately)
        return result
    
    def mount(self, local_folder_path, remote_folder_path):
        self.run_command(['echo', f'{self.password}', '|', f'sshfs', f'{self.username}@{self.hostname}:{remote_folder_path}', f'{local_folder_path}'])
    
    def unmount(self, local_folder_path):
        self.run_command([f'fusermount', '-u', f'{local_folder_path}'])
    
    def push(self, host_file_path, remote_file_path):
        try:
            with SCPClient(self.client.get_transport()) as scp:
                logger.info(f"[INFO] Push file {host_file_path} to {remote_file_path}.")
                scp.put(host_file_path, remote_file_path)
        except Exception as e:
            logger.error(f"[ERROR] Error happened while pushing files. Exception {e}.")
            return
        
    def pull(self, remote_file_path, host_file_path):
        try:
            with SCPClient(self.client.get_transport()) as scp:
                logger.info(f"[INFO] Pull file from {remote_file_path} to {host_file_path}.")
                scp.get(remote_file_path, host_file_path, recursive=True)
        except Exception as e:
            logger.error(f"[ERROR] Error happened while pulling files. Exception {e}.")
            return
    
    def pull_with_wildcard(self, remote_file_path, host_file_path, wildcard):
        result = self.run_command([f'find {remote_file_path} -name "{wildcard}"'])
        remote_files = result["stdout"].splitlines()
        for file in remote_files:
            self.pull(file, host_file_path)

    def remove_directory(self, path, verbosity=False):
        self.run_command(['rm', '-r', path], verbosity=verbosity)

    def make_directory(self, path, verbosity=True):
        self.run_command(['mkdir', '-p', path], verbosity=verbosity)

    def _connect(self, hostname : str, username : str, password : str) -> paramiko.SSHClient:
        ssh = None
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(hostname, username=username, password=password)
        except Exception as e:
            logger.error(f"[ERROR] Error happened while connect to remote arm64 device {hostname}. Exception {e}.")
            exit(1)
        return ssh
    
    def unconnect(self):
        if self.client:
            self.client.close()

class AndroidDevice(Device):
    def __init__(self, info: Dict, workspace: Directory, app_envs: Dict[str, str] = None, skip_battery_check: bool = False):
        super().__init__(app_envs)
        self.workspace = workspace
        self.skip_battery_check = skip_battery_check
        # id is the secure android id queried via "adb shell settings get secure android_id"
        self.id = info.get("id", None)
        # serial is either a USB port (e.g., 'usb:1-5') or an IP address
        self.serial = info.get("serial", None)
        for i in range(1, 10):
            self.adb_shell(['setprop', f'debug.vulkan.layer.{i}', '""'])
        self.adb_shell(['setprop', 'debug.vulkan.layers', '""'])

    def run_task(self, task_packet : TaskPacket):
        if not self.skip_battery_check and self._get_battery_level() <= 20:
            # Put the task back
            with task_packet.lock:
                task_packet.task_deque.append(task_packet.task)
            self.device_status = DeviceStatus.CHARGING
            self.__sleep_and_charge(900, 20, 80)
            self.device_status = DeviceStatus.IDLE
            return
        try:
            self.device_status = DeviceStatus.RUNNING
            stage_varing = task_packet.pipeline.run()
            logger_center(f"Task running successfully")
            logger_center(f"Task Plugin : {' + '.join([plugin.get_plugin_name() for plugin in task_packet.task.get_plugins()])}")
            logger_center(f"Task Name : {task_packet.task.get_name()}")
            result_packet = ResultPacket(task_packet.task, stage_varing)
            result_packet.print()
            new_tasks = task_packet.task.next_task.create(result_packet) if task_packet.task.next_task is not None else []
            with task_packet.lock:
                for new_task in new_tasks:
                    task_packet.task_deque.append(new_task)
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            self.device_status = DeviceStatus.IDLE
        except (Exception, SystemExit) as e:
            self.device_status = DeviceStatus.IDLE
            result_packet = ResultPacket(task_packet.task, None)
            result_packet.print()
            format_exc = traceback.format_exc()
            result_packet.exception = e
            result_packet.format_exc = format_exc
            with task_packet.lock:
                task_packet.task_outputs.append(result_packet)
            MetadataWriter.instance(MetadataWriter).append_task(result_packet)
            logger.error(f"[ERROR] Error happened while running task. Exception {e}.")
            logger.error(f"[ERROR] Error information {format_exc}.")
            return

    def _query_device_info(self) -> None:
        """Query Android device information via adb (name, gpu, ddk)."""
        if self._all_info_queried:
            return
        
        try:
            # Query GPU and DDK from SurfaceFlinger
            result = subprocess.run(
                ['adb', '-s', self.serial, 'shell', 'dumpsys', 'SurfaceFlinger'],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                # Extract GPU model and DDK version
                # Updated regex to support both ARM and Qualcomm GPUs
                match = re.search(r'GLES: (?:ARM|Qualcomm), (.*?), OpenGL ES \d+\.\d+ (.*?)\s', result.stdout)
                if match:
                    self._gpu = re.sub(r'[^A-Za-z0-9_]', '_', match.group(1))
                    self._ddk = match.group(2)
                else:
                    self._gpu = "(N/A)"
                    self._ddk = "(N/A)"
            else:
                self._gpu = "(N/A)"
                self._ddk = "(N/A)"
            
            # Query device model name
            result = subprocess.run(
                ['adb', '-s', self.serial, 'shell', 'getprop', 'ro.product.model'],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                model = result.stdout.strip()
                self._name = model if model else "(N/A)"
            else:
                self._name = "(N/A)"
        
        except Exception as e:
            logger.debug(f"[DEBUG] Failed to query device {self.serial}: {e}")
            self._gpu = "(N/A)"
            self._ddk = "(N/A)"
            self._name = "(N/A)"
        
        finally:
            self._all_info_queried = True

    def clean_workspace(self):
        if self.workspace:
            self.adb_remove_directory(self.workspace.absolute_path)

    def get_unique_id(self):
        return f"android_device@{self.id}"

    def adb_shell(self, command, verbosity=True):
        cmd = ['adb', '-s', self.serial, 'shell'] + command
        return run_command(cmd, verbosity=verbosity)

    def adb_logcat_proc(self, pid, log_file_path):
        proc = subprocess.Popen(['adb', '-s', self.serial, 'logcat', f'--pid={pid}'], stdout=open(log_file_path, 'w'))
        return proc

    def adb_file_exist(self, file_path):
        try:
            result = self.adb_shell(['ls', file_path])
            if 'No such file or directory' in result.stderr:
                return False
            return True
        except:
            return False

    def adb_pull(self, remote_file_path, host_file_path):
        cmd = ['adb', '-s', self.serial, 'pull', remote_file_path, host_file_path]
        return run_command(cmd)

    def adb_pull_with_wildcard(self, remote_file_path, host_file_path, wildcard):
        result = self.adb_shell([f'find {remote_file_path} -name "{wildcard}"'])
        remote_files = result.stdout.splitlines()
        for file in remote_files:
            self.adb_pull(file, host_file_path)
    
    def adb_find_files(self, remote_file_path, wildcard):
        result = self.adb_shell([f'find {remote_file_path} -name "{wildcard}"'])
        remote_files = result.stdout.splitlines()
        return remote_files

    def adb_file_exits(self, file_path):
        result = self.adb_shell(['ls', file_path])
        return result.returncode == 0

    def adb_remove_directory(self, path, verbosity=False):
        self.adb_shell(['rm', '-r', path], verbosity=verbosity)

    def adb_make_directory(self, path, verbosity=True):
        self.adb_shell(['mkdir', '-p', path], verbosity=verbosity)

    def adb_touch_file(self, path):
        self.adb_shell(['touch', path])

    def adb_push(self, host_file_path, remote_file_path):
        cmd = ['adb', '-s', self.serial, 'push', host_file_path, remote_file_path]
        return run_command(cmd)

    def adb_remove(self, remote_file_path):
        self.adb_shell(['rm', remote_file_path])
    
    def install(self,  apk_file_path):
        remote_apk_path = os.path.join("/data", "local", "tmp", os.path.basename(apk_file_path))
        self.adb_push(apk_file_path, remote_apk_path)
        result = self.adb_shell(["pm", "install", "-r", "-g", "-d", remote_apk_path])
        if result.returncode != 0:
            logger.error(f"[ERROR] Apk {apk_file_path} installed error.")
            return result
        time.sleep(2)
        self.adb_remove(remote_apk_path)
        return result
    
    def uninstall(self, app_package_name):
        return self.adb_shell(['pm', 'uninstall', app_package_name])

    def run_app(self, app_package_name):
        app_activity_entry = self.get_app_activity(app_package_name)
        result = self.adb_shell(['am', 'start', 
                    '-a', 'android.intent.action.MAIN', 
                    '-c', 'android.intent.category.LAUNCHER', 
                    '-n', f'{app_activity_entry}'])
        return result

    def is_app_installed(self, app_package_name):
        result = self.adb_shell(['pm', 'list', 'packages', app_package_name])
        return result.returncode == 0 and app_package_name in result.stdout

    def is_app_running(self, app_package_name, verbosity=False):
        result = self.adb_shell(['pidof', app_package_name], verbosity=verbosity)
        return result.returncode == 0 and result.stdout.strip() != ''
    
    def get_app_package_name(self, apk_file_path) -> str:
        result = run_command(["aapt", "dump", "badging", apk_file_path])
        package_name_line = next((line for line in result.stdout.split("\n") if "package: name" in line), None)
        if package_name_line is None:
            logger.warning(f"[WARNING] App {apk_file_path} was not existed.")
        app_package_name = package_name_line.split("'")[1]
        return app_package_name

    def get_app_activity(self, app_package_name, verbosity=True) -> str:
        if not self.is_app_installed(app_package_name):
            return ''
        result = self.adb_shell(["dumpsys", "package", app_package_name, "|", "grep", "-A", "1", "'MAIN'"])
        lines = result.stdout.split('\n')
        for i in range(len(lines)):
            if 'MAIN' in lines[i] and 'Activity' in lines[i+1]:
                activity_line = lines[i+1].strip()
                activity = activity_line.split(' ')[1]
                return activity
        return ''
    
    def get_short_ddk(self):
        return '.'.join(self.get_ddk_version().split()[-1].split('.')[:2])

    def _get_battery_level(self):
        result = self.adb_shell(['dumpsys', 'battery'])
        if result.returncode != 0:
            logger.info("Failed to execute adb command")
            return -1

        for line in result.stdout.splitlines():
            if 'level' in line:
                level = int(line.split(':')[1].strip())
                return level
        return -1

    def __sleep_and_charge(self, time_interval, low_level, to_level):
        if self.skip_battery_check:
            return
        current_level = self._get_battery_level()
        if current_level < 0:
            logger.info(f'device@{self.serial}: battery level unavailable; task will be retried later.')
            return
        logger.info(f'device@{self.serial}: {str(current_level)}')
        if current_level <= low_level:
            while current_level <= to_level:
                logger.info(f'device@{self.serial}: ...')
                time.sleep(time_interval)
                current_level = self._get_battery_level()
                if current_level < 0:
                    logger.info(f'device@{self.serial}: battery level unavailable during charging wait; task will be retried later.')
                    return
                logger.info(f'device@{self.serial}: {str(current_level)}')

    def overwrite_app_files(self, package_name: str, host_file_path: str, app_relative_dir: str = "files") -> str:
        """
        Push a host file to an app's private directory.
        
        Args:
            package_name: The target app's package name
            host_file_path: Path to the host file to push
            app_relative_dir: Relative path within app's data directory (default: "files")
                             Examples: "files", "cache", "databases", etc.
        
        Returns:
            The absolute path of the file in app's private directory
            
        Raises:
            Exception: If any step fails (get app directory, push, or copy)
        """
        import os
        
        try:
            # Step 1: Get app's private directory using run-as pwd
            result = self.adb_shell(['run-as', package_name, 'pwd'], verbosity=False)
            if result.returncode != 0:
                raise Exception(f"Failed to get app directory for {package_name}: {result.stderr}")
            
            app_dir = result.stdout.strip()
            logger.info(f"App directory for {package_name}: {app_dir}")
            
            # Step 2: Determine target filename from host file basename
            target_name = os.path.basename(host_file_path)
            
            # Step 3: Check temp directory accessibility
            temp_dir = '/data/local/tmp'
            check_result = self.adb_shell(['ls', temp_dir], verbosity=False)
            if check_result.returncode != 0:
                raise Exception(f"Temp directory {temp_dir} not accessible. Cannot push file to app ({package_name}).")
            
            # Step 4: Push file to /data/local/tmp
            temp_remote_path = f'{temp_dir}/{target_name}'
            logger.info(f"Pushing {host_file_path} to {temp_remote_path}")
            push_result = self.adb_push(host_file_path, temp_remote_path)
            if push_result.returncode != 0:
                raise Exception(f"Failed to push file. Cannot push file to app ({package_name}).")
            
            # Step 5: Copy from /data/local/tmp to app's target directory using run-as
            target_app_path = f'{app_dir}/{app_relative_dir}/{target_name}'
            logger.info(f"Copying {temp_remote_path} to {target_app_path}")
            result = self.adb_shell(['run-as', package_name, 'cp', temp_remote_path, target_app_path], verbosity=False)
            if result.returncode != 0:
                raise Exception(f"Failed to copy file to app directory: {result.stderr}")
            
            # Step 6: Clean up temporary file
            logger.info(f"Cleaning up temporary file {temp_remote_path}")
            self.adb_remove(temp_remote_path)
            
            logger.info(f"Successfully pushed {target_app_path}")
            return target_app_path
            
        except Exception as e:
            logger.error(f"[ERROR] overwrite_app_files failed: {e}")
            raise

    def file_exists(self, package_name: str, relative_file_path: str) -> bool:
        """
        Check if a file exists in the app's private directory.
        
        Args:
            package_name: The target app's package name
            relative_file_path: Relative path under the app's private directory (e.g. 'files/lib.so')
        
        Returns:
            True if the file exists, False otherwise.
        """
        try:
            # Step 1: Get app's private directory
            result = self.adb_shell(['run-as', package_name, 'pwd'], verbosity=False)
            if result.returncode != 0:
                logger.debug(f"Failed to get app directory for {package_name}")
                return False
            
            app_dir = result.stdout.strip()
            target_path = f"{app_dir}/{relative_file_path}"
            
            # Step 2: Check file existence
            result = self.adb_shell(['run-as', package_name, 'ls', target_path], verbosity=False)
            exists = result.returncode == 0
            logger.debug(f"File {target_path} exists: {exists}")
            return exists
            
        except Exception as e:
            logger.error(f"[ERROR] file_exists check failed: {e}")
            return False
