from util.basic_utils import *
from util.constants import *
from util.device import *
from file_ops.file_generator import *
from pipeline.pipeline import *

class DeviceManager(Singleton):
    def __init__(self, env_config : JsonFile, selected_android_devices : List[str], selected_arm64_devices : List[str], app_envs: Dict[str, str] = None, force_install: bool = False, skip_battery_check: bool = False):
        self._lepus_home_path = env_config[ConfigKey.LEPUS_HOME_ENTRY.value]
        self._app_envs = app_envs if app_envs else {}
        self._force_install = force_install
        self._skip_battery_check = skip_battery_check
        self._prepared_android_apps = {}
        self._device_pool = self._register_device(selected_android_devices, selected_arm64_devices)
        self.print()
        self.__device_outputs = []

    def get_x64_device(self) -> Device:
        return self._device_pool[Platform.X64.value][self.get_x64_device_id()]
    
    def get_x64_device_id(self) -> str:
        result = subprocess.run(['hostname'], capture_output=True, text=True, shell=False)
        if result.returncode != 0:
            return ''
        device_name = result.stdout.strip()
        return f'x64_device@{device_name}'
    
    def get_device_outputs(self):
        ret = self.__device_outputs.copy()
        self.__device_outputs.clear()
        return ret
    
    def set_device_status(self, device : Device, device_status : DeviceStatus):
        device.device_status = device_status

    def is_all_device_idle(self) -> bool:
        for platform_devices in self._device_pool.values():
            for device in platform_devices.values():
                if device.device_status.value != DeviceStatus.IDLE.value and device.device_status.value != DeviceStatus.CHARGING.value:
                    return False
        return True
    

    def find_idle_device(self, platform: Platform, needs_rtp: bool) -> Device:
        # Find idle devices. If RTP is needed, filter devices that support
        device = next(
            (
                device for device in self._device_pool[platform.value].values()
                if device.device_status == DeviceStatus.IDLE and
                (not needs_rtp or device.supports_rtp)
            ),
            None
        )
        if platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            if device is None:
                return None
            if device.is_app_running('com.example.vkreplay') or device.is_app_running('com.lunarg.gfxreconstruct.replay'):
                logger.info(f'[INFO] {device.get_unique_id()} is busy.')
                return None
        if device is not None:
            logger.info(f'[INFO] {device.get_unique_id()} is found.')
        return device

    def unregister_remote_device(self):
        ip_pattern = re.compile(r'^(\d{1,3}\.){3}\d{1,3}(:\d{1,5})?$')
        for device in self._device_pool[Platform.ANDROID.value].values():
            device.clean_workspace()
            # Disconnect remote devices
            serial = getattr(device, 'serial', None)
            if serial and ip_pattern.match(serial):
                try:
                    result = subprocess.run(['adb', 'disconnect', serial], capture_output=True, text=True)
                    if result.returncode == 0:
                        logger.info(f"[INFO] Disconnection successful: {result.stdout.strip()}")
                    else:
                        logger.warning(f"[WARNING] Disconnection failed: {result.stderr.strip()}")
                except Exception as e:
                    logger.error(f"[ERROR] Exception during disconnect {serial}: {e}")
        for device in self._device_pool[Platform.ARM64.value].values():
            device.unconnect()

    def print(self):
        for platform_device in self._device_pool.values():
            for device in platform_device.values():
                logger_center(f"{device.get_unique_id()} is added to device pool.")

    def check_ray_tracing_support(self, device: Device) -> bool:
        if isinstance(device, AndroidDevice):
            try:
                # Define path

                local_vulkaninfo_path = os.path.join(self._lepus_home_path, "bin", "android", "vulkaninfo")
                remote_vulkaninfo_path = "/data/local/tmp/vulkaninfo"
                remote_output_path = "/data/local/tmp/gpuinfo.txt"
                local_output_path = os.path.join(self._lepus_home_path, "gpuinfo.txt")
                # Push binary to Android device and execute
                device.adb_push(local_vulkaninfo_path, remote_vulkaninfo_path)
                device.adb_shell(["chmod", "+x", remote_vulkaninfo_path])
                device.adb_shell([f"{remote_vulkaninfo_path} > {remote_output_path}"])
                device.adb_pull(remote_output_path, local_output_path)
                with open(local_output_path, "r", encoding="utf-8") as f:
                    content = f.read()
                    is_rtp_key_word = "VK_KHR_ray_tracing_pipeline" in content
            except Exception as e:
                logger.error(f"[ERROR] Failed during ray tracing check: {e}")
                return False
            finally:
                try:
                    os.remove(local_output_path)
                except Exception as e:
                    logger.warning(f"[WARNING] Failed to delete gpuinfo.txt: {e}")
            return is_rtp_key_word
        else:
            return False

    def _register_device(self, selected_android_devices=None, selected_arm64_devices=None):
        device_pool = {Platform.X64.value : self._register_x64_device(),
                       Platform.ARM64.value : self._register_arm64_device(selected_arm64_devices),
                       Platform.ANDROID.value : self._register_android_device(selected_android_devices)}
        return device_pool
    
    def _register_arm64_device(self, hostnames: List[str]) -> Dict[str, Device]:
        """Register ARM64 remote devices and query their info immediately."""
        device_dict = {}
        if hostnames is None:
            return device_dict
        for hostname in hostnames:
            device = ARM64Device(
                hostname=hostname,
                username="root",
                password="root",
                workspace=None,
                app_envs=self._app_envs
            )
            device_dict[device.get_unique_id()] = device
        
        # Query device information immediately
        for device in device_dict.values():
            try:
                device._query_device_info()
                logger.info(f"[INFO] Cached device info for {device.get_unique_id()}: "
                          f"GPU={device._gpu}, DDK={device._ddk}")
            except Exception as e:
                logger.warning(f"[WARNING] Failed to query device info for {device.get_unique_id()}: {e}")
        
        return device_dict

    def _register_x64_device(self) -> Dict[str, Device]:
        """Register local X64 device and query its info immediately."""
        hostname = subprocess.run(['hostname'], capture_output=True, text=True, shell=False).stdout.strip()
        device = X64Device(hostname=hostname, app_envs=self._app_envs)
        
        # Query device information immediately
        try:
            device._query_device_info()
            logger.info(f"[INFO] Cached device info for X64: GPU={device._gpu}, DDK={device._ddk}")
        except Exception as e:
            logger.warning(f"[WARNING] Failed to query X64 device info: {e}")
        
        return {device.get_unique_id(): device}
    
    def _query_android_devices_info(self, ip_list: List[str] = None) -> Dict[str, Dict]:
        """
        Query all connected Android devices and their information.
        This is a private discovery method called before creating AndroidDevice instances.
        
        Args:
            ip_list: List of IP addresses to connect to (optional)
            
        Returns:
            Dict mapping android_id to device info dict
        """

        # If ip_list is provided, connect to those remote devices first, so that "adb devices" can list them
        if ip_list:
            for ip in ip_list:
                result = subprocess.run(['adb', 'connect', ip], capture_output=True, text=True, shell=False)
                if result.returncode != 0:
                    raise Exception("Failed to execute adb connect command")
                result = subprocess.run(['adb', 'devices'], capture_output=True, text=True, shell=False)
                if result.returncode != 0:
                    raise Exception("Failed to execute adb devices command")
                pattern = re.compile(rf"^{re.escape(ip)}\b")
                for line in result.stdout.strip().splitlines():
                    if pattern.search(line):
                        logger.info(f"[INFO] Successfully connected to remote device {ip}")
                        break
                else:
                    logger.warning(f"[WARNING] Failed to connect to remote device {ip}")
        
        # Here we'll list all connected devices (including local usb and remote ip devices if ip_list provided)
        result = subprocess.run(['adb', 'devices', '-l'], capture_output=True, text=True, shell=False)
        if result.returncode != 0:
            return None
        
        device_info = {}
        ip_pattern = re.compile(r'^(\d{1,3}\.){3}\d{1,3}:\d{1,5}$')
        
        for line in result.stdout.strip().splitlines()[1:]:
            parts = line.strip().split()
            # Exapmle line:
            # For local usb device:
            # 10AEB632AF00148        device usb:1-5 product:PD2426 model:V2426A device:PD2426 transport_id:3
            # For remote ip device:
            # 192.168.1.100:5555     device product:cheetah model:POCOPHONE_F1 device:cheetah
            serial_number = parts[0]
            # serial_number would be either usb serial or IP:PORT for remote devices
            serial, name_info = None, None
            for part in parts:
                if part.startswith('usb:'):
                    serial = part
                elif part.startswith('model:'):
                    name_info = part.split(":")[1]
            
            if serial is None:
                serial = serial_number
            
            # Query Android system ID for device selection
            device_id = None
            try:
                result_id = subprocess.run(
                    ['adb', '-s', serial, 'shell', 'settings', 'get', 'secure', 'android_id'],
                    capture_output=True, text=True, shell=False, timeout=5
                )
                if result_id.returncode == 0:
                    device_id = result_id.stdout.strip()
            except Exception as e:
                logger.debug(f"[DEBUG] Failed to query android_id for {serial}: {e}")
            
            # Handle duplicate device_id (same device connected via both USB and IP)
            # Prefer IP device over USB device for better remote management capability
            current_is_ip = ip_pattern.match(serial_number)
            
            if device_id in device_info:
                existing_serial = device_info[device_id]["serial"]
                existing_is_ip = ip_pattern.match(existing_serial)
                
                # Replace USB device with IP device if current is IP and existing is USB
                if current_is_ip and not existing_is_ip:
                    device_info[device_id] = {
                        "id": device_id,
                        "serial": serial_number,
                        "name": name_info,
                    }
            else:
                device_info[device_id] = {
                    "id": device_id,
                    "serial": serial,
                    "name": name_info,
                }
        
        return device_info

    def is_android_lepus_so_match(self, device: AndroidDevice, app_package_name: str, so_patterns: list) -> bool:
        """
        Check if device-side lepus SO files match host-side SO files by comparing MD5 hashes.
        Dynamically detects ABI subdirectory under lib and uses direct adb shell md5sum.
        Returns True if all SO files match, False if any mismatch or missing.
        
        Args:
            device: AndroidDevice instance
            app_package_name: Target app package name
            so_patterns: List of SO file patterns (e.g., ["libplugin_*.so", "liblepus_*.so"])
            
        Returns:
            bool: True if all SO files match, False otherwise
        """
        import glob
        import os
        import hashlib

        def file_md5(path):
            with open(path, "rb") as f:
                return hashlib.md5(f.read()).hexdigest()

        # Get APK base path using pm path
        result = device.adb_shell(['pm', 'path', app_package_name])
        if result.returncode != 0 or not result.stdout.strip().startswith('package:'):
            logger.info(f"[INFO] {app_package_name} is not installed, will install APK.")
            return False
        apk_path = result.stdout.strip().split('package:')[-1]
        base_dir = os.path.dirname(apk_path)

        # Dynamically list ABI subdirs under lib
        abi_list_result = device.adb_shell(['ls', f'{base_dir}/lib'])
        if abi_list_result.returncode != 0 or not abi_list_result.stdout.strip():
            logger.info(f"[INFO] No lepus so files found under {base_dir}/lib, will install APK.")
            return False
        abi_list = abi_list_result.stdout.strip().split()

        # Get host-side SO file paths
        so_dir = os.path.join(self._lepus_home_path, "lib", "android")
        host_so_files = []
        for pattern in so_patterns:
            host_so_files.extend(glob.glob(os.path.join(so_dir, pattern)))

        if not host_so_files:
            logger.warning(f"[WARNING] No host-side SO files found matching patterns {so_patterns}")
            return True

        # For each SO file, try all ABI subdirs
        for host_so_path in host_so_files:
            so_name = os.path.basename(host_so_path)
            found = False
            for abi in abi_list:
                device_so_path = f"{base_dir}/lib/{abi}/{so_name}"
                md5_cmd = ['md5sum', device_so_path]
                md5_result = device.adb_shell(md5_cmd)
                if md5_result.returncode == 0 and md5_result.stdout.strip():
                    device_md5 = md5_result.stdout.strip().split()[0]
                    host_md5 = file_md5(host_so_path)
                    if device_md5 != host_md5:
                        logger.info(f"[INFO] Lepus so file updated, will install APK.")
                        return False
                    found = True
                    break
            if not found:
                logger.info(f"[INFO] SO {so_name} not found in any ABI subdir, will install APK.")
                return False

        logger.info(f"[INFO] No lepus so file updated for {app_package_name}, will skip APK installation.")
        return True

    def _setup_android_apps(self, device: AndroidDevice, install_apk_paths: List[str], force_install: bool = False) -> None:
        """
        Setup Android device: intelligently install APK based on installation status and lepus SO match.
        - If force_install is True: always install APK (allows downgrade via -d flag in device.install())
        - If APK not installed: install APK
        - If APK installed: check lepus SO files match
        - If SO files mismatch: install APK
        - If SO files match: skip install
        
        Args:
            device: AndroidDevice instance to setup
            install_apk_paths: List of APK paths to check and install if needed
            force_install: When True, skip version checks and reinstall APKs
        """
        so_patterns = [
            "libplugin_*.so",
            "liblepus_*.so",
            "libVkLayer_arm_lepus.so"
        ]

        for apk_path in install_apk_paths:
            app_package_name = device.get_app_package_name(apk_path)
            need_install = False
            
            if force_install:
                logger.info(f"[INFO] Force install enabled, will install APK {app_package_name}...")
                need_install = True
            elif not device.is_app_installed(app_package_name):
                logger.info(f"[INFO] APK {app_package_name} not installed, will install APK...")
                need_install = True
            else:
                # APK installed, check lepus SO files match
                if not self.is_android_lepus_so_match(device, app_package_name, so_patterns):
                    need_install = True
            
            # Install APK if needed
            if need_install:
                result = device.install(apk_path)
                if result.returncode != 0:
                    raise RuntimeError(f"Failed to install {app_package_name}")
            
            # Always run and stop app
            device.run_app(app_package_name)
            time.sleep(2)
            device.adb_shell(['am', 'force-stop', app_package_name])

    def ensure_android_app_ready(self, device: AndroidDevice, apk_path: str) -> None:
        device_id = device.get_unique_id()
        prepared_apps = self._prepared_android_apps.setdefault(device_id, set())
        if apk_path in prepared_apps:
            return
        self._setup_android_apps(device, [apk_path], self._force_install)
        prepared_apps.add(apk_path)

    def _register_android_device(self, selected_devices=None) -> Dict[str, Device]:
        """Register Android devices from discovery and query their info immediately."""
        ip_pattern = re.compile(r'^(\d{1,3}\.){3}\d{1,3}:\d{1,5}$')
        ip_devices = []
        if selected_devices:
            for selected_info in selected_devices:
                if ip_pattern.match(selected_info):
                    ip_devices.append(selected_info)
                else:
                    logger.warning(f"[WARNING] {selected_info} is not a valid IP. Remember to specify the port number.")
        
        device_dict = {}
        devices_info = self._query_android_devices_info(ip_devices)
        if devices_info is None or len(devices_info) <= 0:
            logger.error(f"[WARNING] No android device connected")
            return device_dict
        logger.info(f"[INFO] {len(devices_info)} devices has been found.")
        
        if selected_devices:
            # Filter devices from devices_info by device id (secure android id) or IP address
            # Handle two types of identifiers:
            # 1. Android ID (secure android_id from settings) for local usb devices
            # 2. IP address (IP:PORT format for remote devices) for remote devices
            infos = []
            for sel in selected_devices:
                if ip_pattern.match(sel):
                    # Selected item is an IP address, search by serial (which stores IP:PORT for remote devices)
                    match = next((info for info in devices_info.values() if info["serial"] == sel), None)
                    if match:
                        infos.append(match)
                    else:
                        logger.warning(f"[WARNING] IP device {sel} not found in devices_info")
                else:
                    # Selected item is android_id, directly look up in devices_info dict
                    if sel in devices_info:
                        infos.append(devices_info[sel])
                    else:
                        logger.warning(f"[WARNING] Device with android_id {sel} not found in devices_info")
        else:
            infos = list(devices_info.values())
        
        # Register all devices
        for info in infos:
            if info is None:
                continue
            device = AndroidDevice(info, workspace=None, app_envs=self._app_envs, skip_battery_check=self._skip_battery_check)
            device.supports_rtp = self.check_ray_tracing_support(device)
            device_dict[device.get_unique_id()] = device
            logger.info(f"[INFO] Android device {device.get_unique_id()} register completed.")
        
        # Query device information immediately
        for device in device_dict.values():
            try:
                device._query_device_info()
                logger.info(f"[INFO] Cached device info for {device.get_unique_id()}: "
                          f"GPU={device._gpu}, DDK={device._ddk}")
            except Exception as e:
                logger.warning(f"[WARNING] Failed to query device info for {device.get_unique_id()}: {e}")
        
        return device_dict
