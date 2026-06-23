import re
from typing import List, Dict
from util.singleton import *
from util.data_info import *
from file_ops.file import *
from plugin import *

class FileManager(Singleton):
    def __init__(self, output_home_path : str, job_name : str, job_id : int):
        self._job_id = job_id
        self._job_name = job_name
        self._output_entry = Directory(os.path.join(output_home_path, job_name, str(job_id)))
        logger.info(f"[INFO] Preparing output entry {self._output_entry.absolute_path}.")
        self._output_entry.create()

    @property
    def job_id(self):
        return self._job_id
    
    @property
    def job_name(self):
        return self._job_name

    def get_output_entry_path(self):
        return self._output_entry.absolute_path

    def dispatch_workspace(self, run_info_dict : Dict[Plugin, RunInfo], work_dir_name : str) -> Directory:
        workspace = Directory(os.path.join(self._output_entry.absolute_path, work_dir_name))
        if not workspace.exist():
            workspace.create()
        sub_work_dir_name = f"run_{self._find_max_sub_workspace(workspace) + 1}"
        for plugin, run_info in run_info_dict.items():
            sub_work_dir_name = plugin.append_output_suffix(sub_work_dir_name, run_info)
        sub_workspace = workspace.openin(sub_work_dir_name)
        sub_workspace.create()
        return sub_workspace
    
    def check_output_files(self, directory : Directory, plugin : Plugin):
        patterns = plugin.get_output_patterns()
        for pattern in patterns:
            result = self._file_exists(directory, pattern)
            if not result:
                return False
        return True

    def fetch_output_files(self, directory : Directory, pattern : str) -> List[str]:
        if not directory.exist():
            logger.error(f"[ERROR] Directory {directory.absolute_path} does not exist.")
            return []
        files = directory.search(pattern)
        if len(files) <= 0:
            logger.error(f"[ERROR] Can not search files {os.path.join(directory.absolute_path, pattern)} in directory {directory.absolute_path}.")
        return files
    
    def _file_exists(self, directory : Directory, pattern : str):
        if not directory.exist():
            logger.error(f"[ERROR] Directory {directory.absolute_path} does not exist.")
            return False
        files = directory.search(pattern)
        return files

    def dispatch_merged_workspace(self, static_workspace: Directory, layer_workspace: Directory) -> Directory:
        """Allocate a merged output directory adjacent to the static/layer run dirs.

        The directory is named ``run_{N}_merged_from_{A}_{B}/`` where N is the
        next sequential ID, A is the static run's ID, and B is the layer run's ID.

        Args:
            static_workspace: Workspace of the static_analyzer run (e.g. run_1+…).
            layer_workspace:  Workspace of the layer run (e.g. run_2+…).

        Returns:
            A newly created Directory for the merged output.
        """
        content_dir = Directory(os.path.dirname(static_workspace.absolute_path))
        static_id = self._parse_run_id(static_workspace.absolute_path)
        layer_id = self._parse_run_id(layer_workspace.absolute_path)
        next_id = self._find_max_sub_workspace(content_dir) + 1
        merged_name = f"run_{next_id}_merged_from_{static_id}_{layer_id}"
        merged_dir = content_dir.openin(merged_name)
        merged_dir.create()
        return merged_dir

    def _parse_run_id(self, path: str) -> int:
        match = re.match(r'run_(\d+).*', os.path.basename(path))
        return int(match.group(1)) if match else 0

    def _find_max_sub_workspace(self, workspace : Directory):
        sub_workspaces = [folder for folder in workspace.search("run_*") if os.path.isdir(folder)]
        max_num = 0
        for sub_workspace in sub_workspaces:
            match = re.match(r'run_(\d+).*', os.path.basename(sub_workspace))
            if match:
                num = int(match.group(1))
                max_num = num if num > max_num else max_num
        return max_num
    
    def get_remote_workspace(self, work_dir_name : str, remote_home : str):
        workspace = Directory(os.path.join(remote_home, work_dir_name))
        return workspace
    
    def prepare_android_workspace(self, device : "AnroidDevice"):
        workspace = device.workspace
        device.adb_make_directory(workspace.absolute_path, verbosity=False)

    def prepare_arm64_workspace(self, device : "ARM64Device"):
        workspace = device.workspace
        device.make_directory(workspace.absolute_path, verbosity=False)

    def get_remote_app_home_path(self, vulkan_app):
        result = run_command(["aapt", "dump", "badging", vulkan_app.absolute_path])
        package_name_line = next((line for line in result.stdout.split("\n") if "package: name" in line), None)
        if package_name_line is None:
            logger.warning(f"[WARNING] App {vulkan_app.absolute_path} was not existed.")
        app_package_name = package_name_line.split("'")[1]
        return os.path.join('/sdcard', 'Android', 'data', app_package_name, 'files')
    