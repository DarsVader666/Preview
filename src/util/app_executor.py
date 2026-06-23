import subprocess
from typing import List
from util.device import *
from file_ops.file import *
from util.basic_utils import logger

class AppExecutor:
    def __init__(self, device : Device, log_file : GenericFile, app_name : str):
        self._device = device
        self._log_file = log_file
        self._app_name = app_name

    def _wait_for_process_start(self) -> str:
        pass

    def _wait_for_process_end(self):
        pass

    def _start_catch_log(self, pid : str) -> subprocess.Popen:
        return None

    def _end_catch_log(self, log_process : subprocess.Popen):
        if log_process is not None:
            log_process.terminate()

    def _start_app(self, app_args : str):
        pass

    def _end_app(self):
        pass

    def run_app(self, app_args : str):
        self._end_app()
        self._start_app(app_args)
        pid = self._wait_for_process_start()
        if not pid:
            logger.error(f"[ERROR] Application {self._app_name} starts failed, no pid found! Application exiting.")
            return
        logger.info(f'[INFO] Application starts. Process pid:{pid}.')
        logcat_proc = self._start_catch_log(pid)
        logger.info('[INFO] Vulkan app running.')
        self._wait_for_process_end()
        self._end_catch_log(logcat_proc)
        self._end_app()
        logger.info(f'[INFO] Application ends. Process pid:{pid}.')

class AppExecutorAndroid(AppExecutor):
    def __init__(self, 
                 device : AndroidDevice, 
                 log_file : LogFile, 
                 app_package_name : str,
                 process_running_func = None):
        if not device.is_app_installed(app_package_name):
            logger.error(f"[ERROR] App package name {app_package_name} is not installed.")
            exit(1)
        super().__init__(device, log_file, app_package_name)
        self._app_activity_entry = device.get_app_activity(app_package_name)
        self._process_running_func = process_running_func

    def get_package_name(self):
        return self._app_name

    def _parse_info_by_apk(self, vulkan_app : GenericFile):
        result = run_command(["aapt", "dump", "badging", vulkan_app.absolute_path])
        package_name_line = next((line for line in result.stdout.split("\n") if "package: name" in line), None)
        if package_name_line is None:
            logger.warning(f"[WARNING] App {vulkan_app.absolute_path} was not existed.")
        app_package_name = package_name_line.split("'")[1]
        activity_entry_line = next(line for line in result.stdout.split("\n") if "launchable-activity: name" in line)
        app_activity_entry = activity_entry_line.split("'")[1]
        return app_package_name, app_activity_entry

    def _start_app(self, app_args : str):
        self._grant_permissions()
        command = ['am', 'start', 
                    '-a', 'android.intent.action.MAIN', 
                    '-c', 'android.intent.category.LAUNCHER', 
                    '-n', f'{self._app_activity_entry}']
        if app_args:
            command.append(app_args)
        self._device.adb_shell(command)

    def _end_app(self):
        self._device.adb_shell(['am', 'force-stop', self._app_name])

    def _grant_permissions(self):
        # Root
        self._device.adb_shell(['setenforce', '0'])
        self._device.adb_shell(['appops', 'set', self._app_name, 'android:legacy_storage', 'allow'])
        self._device.adb_shell(['appops', 'set', self._app_name, 'MANAGE_EXTERNAL_STORAGE', 'allow'])
        self._device.adb_shell(['pm', 'grant', self._app_name, 'android.permission.READ_EXTERNAL_STORAGE'])
        self._device.adb_shell(['pm', 'grant', self._app_name, 'android.permission.WRITE_EXTERNAL_STORAGE'])
        self._device.adb_shell(['pm', 'grant', self._app_name, 'android.permission.MANAGE_EXTERNAL_STORAGE'])

    def _wait_for_process_start(self):
        logger.info(f'[INFO] Waiting for vulkan app start: {self._app_name}...')
        retry_max_time = 1000
        retry_time = 0
        pid = ""
        while not pid and retry_time < retry_max_time:
            result = subprocess.run(['adb', '-s', self._device.serial, 'shell', 'pidof', f'{self._app_name}'], text=True, capture_output=True)
            pid = result.stdout.strip()
            if not pid:
                retry_time += 1
        return pid

    def _wait_for_process_end(self, timeout=1800):
        elapsed = 0
        interval = 1  # Check interval in seconds  
        process_running_func = self.__is_process_running if self._process_running_func is None else self._process_running_func 
        while process_running_func():
            time.sleep(interval)
            elapsed += interval
            if elapsed % 100 == 0:
                logger.info(f"[INFO] Application {self._app_name} is running ...{'.' * (elapsed // 100)}")
            if elapsed >= timeout:
                logger.info(f"[INFO] Application {self._app_name} timed out after {str(timeout)} seconds.")
                self._end_app()
                break
    
    def _start_catch_log(self, pid):
        return self._device.adb_logcat_proc(pid, self._log_file.absolute_path)

    def __is_process_running(self):
        pid_cmd = ['adb', '-s', self._device.serial, 'shell', 'pidof', self._app_name]
        result = subprocess.run(pid_cmd, text=True, capture_output=True)
        return result.stdout.strip() != ''
    
class AppExecutorLinux(AppExecutor):
    def __init__(self, 
                 device : LinuxDevice, 
                 log_file : LogFile, 
                 vulkan_app : GenericFile,
                 process_running_func = None):
        super().__init__(device, log_file, os.path.basename(vulkan_app.absolute_path))
        if not vulkan_app.exist():
            logger.error(f"[ERROR] Binary app {vulkan_app.absolute_path} does not exist.")
            exit(1)
        self._vulkan_app = vulkan_app
        self._process_running_func = process_running_func
        self.process = None
        self.run_result = None
    
    def _start_app(self, app_args : str):
        self.process = subprocess.Popen(' '.join([self._vulkan_app.absolute_path, app_args]), shell=True, stdout=open(self._log_file.absolute_path, 'w'))

    def _end_app(self):
        if self.process is not None:
            self.process.kill()

    def _wait_for_process_start(self):
        logger.info(f'[INFO] Waiting for vulkan app start: {self._app_name}...')
        pid = ''
        if self.process.poll() is not None:
            return pid
        return self.process.pid

    def _wait_for_process_end(self, timeout=1800):
        elapsed = 0
        interval = 1  # Check interval in seconds
        is_process_finished_func = self.__is_process_running if self._process_running_func is None else self._process_running_func
        while is_process_finished_func():
            time.sleep(interval)
            elapsed += interval
            if elapsed >= timeout:
                logger.info(f"[INFO] Process {self._app_name} timed out after {str(timeout)} seconds.")
                self._end_app()
                self.run_result = 'time out'
                break
        # TODO
        self.run_result = 'pass' if self.process.returncode == 0 else 'fail'

    def __is_process_running(self):
        return self.process.poll() is None

class AppExecutorARM(AppExecutor):
    def __init__(self, 
                 device : ARM64Device, 
                 log_file : LogFile, 
                 vulkan_app : GenericFile,
                 process_running_func = None):
        super().__init__(device, log_file, os.path.basename(vulkan_app.absolute_path))
        self._vulkan_app = vulkan_app
        self._process_running_func = process_running_func
    
    def _start_app(self, app_args : str):
        log_file_path = os.path.join(self._device.workspace.absolute_path, os.path.basename(self._log_file.absolute_path))
        if self._device.run_command(["ls", log_file_path])["stdout"]:
            self._device.run_command(["rm", log_file_path])
        self._device.run_command(["touch", log_file_path])
        self._device.run_command_with_env(["nohup", self._vulkan_app.absolute_path, app_args, ">", log_file_path, "2>&1", "<", "/dev/null", "&"], read_immediately=False)

    def _end_app(self):
        self._device.run_command(["pkill", "-9", os.path.basename(self._vulkan_app.absolute_path)])

    def _wait_for_process_start(self):
        logger.info(f'[INFO] Waiting for vulkan app start: {self._app_name}...')
        retry_max_time = 1000
        retry_time = 0
        pid = ""
        while not pid and retry_time < retry_max_time:
            result = self._device.run_command(["pgrep", "-f", os.path.basename(self._vulkan_app.absolute_path)], verbosity=False)
            pid = result["stdout"].strip()
            if not pid:
                retry_time += 1
        return pid

    def _wait_for_process_end(self, timeout=1800):
        elapsed = 0
        interval = 1  # Check interval in seconds
        is_process_finished_func = self.__is_process_running if self._process_running_func is None else self._process_running_func
        while is_process_finished_func():
            time.sleep(interval)
            elapsed += interval
            if elapsed % 100 == 0:
                logger.info(f"[INFO] Application {self._app_name} is running ...{'.' * (elapsed // 100)}")
            if elapsed >= timeout:
                logger.info(f"[INFO] Process {self._app_name} timed out after {str(timeout)} seconds.")
                self._end_app()
                self.run_result = 'time out'
                break

    def _end_catch_log(self, log_process : subprocess.Popen):
        log_file_path = os.path.join(self._device.workspace.absolute_path, os.path.basename(self._log_file.absolute_path))
        self._device.pull(log_file_path, self._log_file.absolute_path)

    def __is_process_running(self):
        return self._device.run_command(["pgrep", "-f", os.path.basename(self._vulkan_app.absolute_path)], verbosity=False)["stdout"]