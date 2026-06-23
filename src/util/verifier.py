import os
import glob
import filecmp
import gzip
import hashlib
import numpy as np
from PIL import Image
from typing import Tuple, Dict
from util.basic_utils import logger
from util.device import *
from task.task import *
from file_ops.file import *

class GoldenFileManager(Singleton):
    def __init__(self, env_config : JsonFile, branch_name : str):
        self._golden_file_entry = Directory(os.path.join(env_config[ConfigKey.GOLDEN_FILE_ENTRY.value], branch_name))
        if not self._golden_file_entry.exist():
            logger.error(f"[ERROR] Golden file directory for branch '{branch_name}' does not exist: {self._golden_file_entry.absolute_path}")
            exit(-1)

    def get_golden_file_entry(self):
        return self._golden_file_entry
    
    def get_verify_entry_path(self, device : Device, platform : Platform, exection_mode : str, content_name : str):
        verify_entry = self._golden_file_entry.openin(exection_mode).openin(platform.value)
        if isinstance(device, AndroidDevice) and platform in [Platform.ANDROID, Platform.ANDROID32]:
            device_gpu = device.get_gpu_model()
            device_ddk = device.get_short_ddk()
            verify_entry = verify_entry.openin("_".join([device_gpu, "ddk", device_ddk]))
        verify_entry = verify_entry.openin(content_name)
        return verify_entry

class Verifier:
    def __init__(self, 
                 task : Task):
        golden_file_manager = GoldenFileManager.instance(GoldenFileManager)
        self._golden_file_entry = golden_file_manager.get_golden_file_entry()
        self._task = task

    @staticmethod
    def _is_gzip_file(file_path: str) -> bool:
        try:
            with open(file_path, 'rb') as f:
                return f.read(2) == b'\x1f\x8b'
        except OSError:
            return False

    @staticmethod
    def _calculate_content_md5_maybe_gzip(file_path: str) -> str:
        hash_md5 = hashlib.md5()
        try:
            if Verifier._is_gzip_file(file_path):
                with gzip.open(file_path, 'rb') as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        hash_md5.update(chunk)
            else:
                with open(file_path, 'rb') as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        hash_md5.update(chunk)
            return hash_md5.hexdigest()
        except OSError as e:
            logger.warning(f"[WARNING] Failed to read file for md5: {file_path}, error: {e}")
            return ""

    @staticmethod
    def _files_equal_maybe_gzip(file_path1: str, file_path2: str) -> bool:
        md5_1 = Verifier._calculate_content_md5_maybe_gzip(file_path1)
        md5_2 = Verifier._calculate_content_md5_maybe_gzip(file_path2)
        return (md5_1 != "") and (md5_1 == md5_2)

    def verify(self) -> VerifyResult:
        pass

# GoldenImageVerifier
class GoldenImageVerifier(Verifier):
    def __init__(self, 
                 task : TraceReplayTask):
        super().__init__(task)

    def verify(self) -> VerifyResult:
        if not isinstance(self._task.device, AndroidDevice):
            logger.warning("[WARNING] Verify layer only support on android device.")
            return VerifyResult.VERIFIER_FAIL
        verify_entry = GoldenFileManager.instance(GoldenFileManager).get_verify_entry_path(self._task.device, self._task.platform, "layer", self._task.content.content_name)
        verify_entry = self.get_sub_verify_entry(verify_entry)
        if not verify_entry:
            logger.warning(f"[WARNING] Golden file entry {verify_entry.absolute_path} does not exist.")
            return VerifyResult.VERIFIER_FAIL 
        if self._task.has_plugin(CoreAnalyzer.__name__) or self._task.has_plugin(TraceSliceGfxr.__name__) or self._task.has_plugin(TraceSliceVktrace.__name__):
            logger.info(f"[INFO] Verify layer content {self._task.content.content_name} by golden file {verify_entry.absolute_path}")
            if self.__check_ppm_golden_files(verify_entry, self._task.workspace, self._task.content.content_information):
                return VerifyResult.PASS
            else:
                return VerifyResult.FAIL
        else:
            logger.warning(f"[WARNING] The image golden validation did not detect any supported plugins.")
            return VerifyResult.VERIFIER_FAIL

    def get_sub_verify_entry(self, verify_entry : Directory) -> Directory:
        if self._task.has_plugin(TraceSliceGfxr.__name__):
            run_info = self._task.get_run_info(TraceSliceGfxr.__name__)
            return verify_entry.openin(str(run_info.get_target_frame())).openin(f"{run_info.get_cmd_buf_begin_id()}_{run_info.get_slice_pass_start_id()}")
        elif self._task.has_plugin(TraceSliceVktrace.__name__):
            run_info = self._task.get_run_info(TraceSliceVktrace.__name__)
            return verify_entry.openin(str(run_info.get_target_frame())).openin(f"{run_info.get_begin_gid()}_{run_info.get_end_gid()}")
        elif self._task.has_plugin(CoreAnalyzer.__name__):
            core_analyzer = PluginManager.instance(PluginManager).get_plugin(CoreAnalyzer.__name__)
            core_analyzer_run_info = self._task.get_run_info_dict()[core_analyzer]
            if (len(core_analyzer_run_info.get_target_frames()) != 1):
                logger.error("[ERROR] The length of target frames must be one when the core analyzer plugin validation is enabled.")
                exit(1)
            return verify_entry.openin(str(core_analyzer_run_info.get_target_frames()[0]))

    def __check_ppm_golden_files(self, golden_file_entry : Directory, output_file_entry : Directory, content_information : Dict) -> bool:
        try:
            golden_file_paths = [file for file in os.listdir(golden_file_entry.absolute_path) if file.endswith('.bin')]
            output_file_paths = [file for file in os.listdir(output_file_entry.absolute_path) if file.endswith('.bin')]
            if len(golden_file_paths) != len(output_file_paths):
                logger.info(f"golden files is {len(golden_file_paths)}, output files is {len(output_file_paths)}")
                return False
            golden_file_paths.sort()
            output_file_paths.sort()
            if golden_file_paths != output_file_paths:
                logger.info(f"golden files and output files are not the same")
                return False
            diff_picture_cnt = 0
            for golden_file_path, output_file_path in zip(golden_file_paths, output_file_paths):
                output_file_path = os.path.join(output_file_entry.absolute_path, output_file_path)
                golden_file_path = os.path.join(golden_file_entry.absolute_path, golden_file_path)
                if filecmp.cmp(output_file_path, golden_file_path):
                    # check ppm file with no error tolerance, if has diff, fail
                    if not self.__check_single_ppm(output_file_path, golden_file_path, ".ppm", 0, 0):
                        logger.info(f"{output_file_path} and golden bin files are the same, but ppm files are different")
                        return False
                else:
                    # if not using the pixel_diff_threshold and max_error_rate, then check ppm file with error tolerance
                    # plus file count threshold
                    try:
                        max_error_rate = content_information["max_error_rate"]
                    except KeyError:        
                        max_error_rate = 5
                    try:
                        pixel_diff_threshold = content_information["pixel_diff_threshold"]
                    except KeyError:   
                        pixel_diff_threshold = 25
                    if not self.__check_single_ppm(output_file_path, golden_file_path, ".ppm", pixel_diff_threshold, max_error_rate):
                        diff_picture_cnt += 1
            try:
                max_diff_image_rate = content_information["max_diff_image_rate"]
            except KeyError:
                max_diff_image_rate = 0         
            if len(golden_file_paths) != 0 and diff_picture_cnt / len(golden_file_paths) * 100 > max_diff_image_rate:
                logger.info(f"Diff picture rate is {diff_picture_cnt / len(golden_file_paths) * 100}%, which is larger than {max_diff_image_rate}%")
                return False
            return True
        except Exception as e:
            logger.error(f"Exception in snapshot test: {e}")
            return False
    
    def __check_single_ppm(self, output_file : str, golden_file : str, suffix : str, pixel_diff_threshold : int, max_error_rate : int):
        output_ppm = output_file.replace(".bin", suffix)
        golden_ppm = golden_file.replace(".bin", suffix)
        if not os.path.exists(output_ppm) or not os.path.exists(golden_ppm):
            return False
        image1 = Image.open(output_ppm)
        image2 = Image.open(golden_ppm)
        img1_array = np.array(image1)
        img2_array = np.array(image2)
        if img1_array.shape != img2_array.shape:
            raise ValueError("Images do not have the same dimensions!")
        # Pixels are considered different if any RGB channel has a difference >= a constant threshold
        diff = np.any(np.abs(img1_array - img2_array) > pixel_diff_threshold, axis=-1)
        num_diff_pixels = np.sum(diff)
        total_pixels = img1_array.shape[0] * img1_array.shape[1]
        error_rate = (num_diff_pixels / total_pixels) * 100
        return error_rate <= max_error_rate

# CPPGoldenVerifier
class CppGoldenVerifier(Verifier):
    def __init__(self, task : TraceReplayTask):
        super().__init__(task)
    
    # cpp_golden_file_test
    def verify(self) -> VerifyResult:
        verify_entry = GoldenFileManager.instance(GoldenFileManager).get_verify_entry_path(self._task.device, self._task.platform, "static_analyzer", self._task.content.content_name)
        verify_entry = self.get_sub_verify_entry(verify_entry)
        if not verify_entry:
            return VerifyResult.VERIFIER_FAIL
        logger.info(f"[INFO] Verify Static content {self._task.content.content_name} by golden file {verify_entry.absolute_path}.")
        if not self._task.has_plugin(CoreAnalyzer.__name__) and not self._task.has_plugin(MemoryProfiler.__name__):
            return VerifyResult.VERIFIER_FAIL 
        golden_file_bundle = FileBundle(verify_entry, [CoreAnalyzerFilePattern.RP_GRAPH.value, MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value])
        if self._task.has_plugin(CoreAnalyzer.__name__):
            output_files = self._task.file_bundle.get_files(CoreAnalyzerFilePattern.RP_GRAPH.value)
            golden_files = golden_file_bundle.get_files(CoreAnalyzerFilePattern.RP_GRAPH.value)
            # If no output json files
            if len(output_files) <= 0:
                logger.warning(f"[WARNING] No output json files in {self._task.file_bundle.get_bundle_entry().absolute_path}.")
                return VerifyResult.NO_OUTPUT
            # If no golden json files
            if len(golden_files) <= 0:
                logger.warning(f"[WARNING] Golden json files do not exist in {verify_entry.absolute_path}.")
                return VerifyResult.VERIFIER_FAIL
            if (len(output_files) != len(golden_files)):
                return VerifyResult.FAIL
            for output_file, golden_file in zip(output_files, golden_files):
                if not filecmp.cmp(output_file.absolute_path, golden_file.absolute_path, shallow=False):
                    return VerifyResult.FAIL
            return VerifyResult.PASS
        elif self._task.has_plugin(MemoryProfiler.__name__):
            output_files = self._task.file_bundle.get_files(MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value)
            golden_files = golden_file_bundle.get_files(MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value)
            if len(output_files) <= 0:
                logger.warning(f"[WARNING] No output json files in {self._task.file_bundle.get_bundle_entry().absolute_path}.")
                return VerifyResult.NO_OUTPUT
            if  len(golden_files) <= 0:
                logger.warning(f"[WARNING] Golden json files do not exist in {verify_entry.absolute_path}.")
                return VerifyResult.VERIFIER_FAIL
            golden_file_md5 = self.__calculate_md5(golden_files[0].absolute_path)
            output_file_md5 = self.__calculate_md5(output_files[0].absolute_path)
            return VerifyResult.PASS if golden_file_md5 == output_file_md5 else VerifyResult.FAIL
        return VerifyResult.VERIFIER_FAIL
        
    def get_sub_verify_entry(self, verify_entry : Directory) -> Directory:
        if self._task.has_plugin(CoreAnalyzer.__name__):
            core_analyzer = PluginManager.instance(PluginManager).get_plugin(CoreAnalyzer.__name__)
            core_analyzer_run_info = self._task.get_run_info_dict()[core_analyzer]
            if (len(core_analyzer_run_info.get_target_frames()) != 1):
                logger.error("[ERROR] The length of target frames must be one when the core analyzer plugin validation is enabled.")
                exit(1)
            return verify_entry.openin(str(core_analyzer_run_info.get_target_frames()[0]))
        return verify_entry

    def __calculate_md5(self, file_path):
        hash_md5 = hashlib.md5()
        try:
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_md5.update(chunk)
            return hash_md5.hexdigest()
        except FileNotFoundError:
            logger.info(f"In calculate_md5: File not found: {file_path}")
            return None
        except Exception as e:
            logger.info(f"In calculate_md5: File: {file_path}, An error occurred: {e}")
            return None

class ResourceFootprintVerifier(Verifier):
    def __init__(self, task : TraceReplayTask):
        super().__init__(task)

    # resource_footprint_test
    def verify(self) -> VerifyResult:
        verify_entry = GoldenFileManager.instance(GoldenFileManager).get_verify_entry_path(self._task.device, self._task.platform, "static_analyzer", self._task.content.content_name)
        verify_entry = self.get_sub_verify_entry(verify_entry)
        if not verify_entry:
            return VerifyResult.VERIFIER_FAIL
        logger.info(f"[INFO] Verify resource footprint {self._task.content.content_name} by golden file {verify_entry.absolute_path}.")
        if not self._task.has_plugin(CoreAnalyzer.__name__):
            return VerifyResult.VERIFIER_FAIL 
        golden_file_bundle = FileBundle(verify_entry, [CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value])
        if self._task.has_plugin(CoreAnalyzer.__name__):
            output_files = self._task.file_bundle.get_files(CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value)
            golden_files = golden_file_bundle.get_files(CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value)
            # If no output json files
            if len(output_files) <= 0:
                logger.warning(f"[WARNING] No output json files in {self._task.file_bundle.get_bundle_entry().absolute_path}.")
                return VerifyResult.NO_OUTPUT
            # If no golden json files
            if len(golden_files) <= 0:
                logger.warning(f"[WARNING] Golden json files do not exist in {verify_entry.absolute_path}.")
                return VerifyResult.VERIFIER_FAIL
            if (len(output_files) != len(golden_files)):
                return VerifyResult.FAIL
            for output_file, golden_file in zip(output_files, golden_files):
                if not Verifier._files_equal_maybe_gzip(output_file.absolute_path, golden_file.absolute_path):
                    return VerifyResult.FAIL
            return VerifyResult.PASS
        return VerifyResult.VERIFIER_FAIL
    
    def get_sub_verify_entry(self, verify_entry : Directory) -> Directory:
        if self._task.has_plugin(CoreAnalyzer.__name__):
            core_analyzer = PluginManager.instance(PluginManager).get_plugin(CoreAnalyzer.__name__)
            core_analyzer_run_info = self._task.get_run_info_dict()[core_analyzer]
            if (len(core_analyzer_run_info.get_target_frames()) != 1):
                logger.error("[ERROR] The length of target frames must be one when the core analyzer plugin validation is enabled.")
                exit(1)
            return verify_entry.openin(str(core_analyzer_run_info.get_target_frames()[0]))
        return verify_entry

# TODO
class CrashVerifier(Verifier):
    def __init__(self, 
                 task : TraceReplayTask,
                 log_file_path : str,):
        super().__init__(task)
        self._log_file_path = log_file_path

    # Layer Crash Test
    def verify(self) -> VerifyResult:
        # TODO slice log file verify
        log_file = LogFile(self._log_file_path)
        if not log_file.exist() or os.path.getsize(log_file.absolute_path) <= 0:
            logger.warning(f"[WARNING] Log file {log_file.absolute_path} does not exist.")
            return VerifyResult.NO_OUTPUT
        vktrace_normal_return = False
        gfxr_normal_return = False
        lepus_normal_return = False
        with open(log_file.absolute_path, 'r') as file:
            for line in file:
                # Crash will occur on root device while exiting (The cause may be the vkresult.json)
                # if "--------- beginning of crash" in line:
                #     return VerifyResult.FAIL
                if "vkreplay_main returned 0" in line or "vkreplay: ================== End timer" in line or "Render Pass trim finished" in line:
                    vktrace_normal_return = True
                if "Measured FPS" in line or "Total time" in line:
                    gfxr_normal_return = True
                if "PluginManager: All plugins unregister" in line or "Total frames: " in line:
                    lepus_normal_return = True
        if self._task.content.type.value == FileType.GFXR.value and gfxr_normal_return:
            return VerifyResult.PASS
        elif self._task.content.type.value == FileType.VKTRACE.value and vktrace_normal_return:
            return VerifyResult.PASS
        elif lepus_normal_return:
            return VerifyResult.PASS
        return VerifyResult.FAIL
       
class PageGoldenVerifier(Verifier):
    def __init__(self, task: Task, ignore_list=None):
        super().__init__(task)
        self.ignore_list = ignore_list if ignore_list is not None else []

    def verify(self) -> VerifyResult:
        # 1. Build golden and output lepus_report paths
        content_name = self._task.content.content_name
        golden_path = os.path.join(self._golden_file_entry.absolute_path, "static_analyzer", "x64", content_name, "lepus_report")
        output_path = os.path.join(self._task.workspace.absolute_path, "lepus_report")
        # 2. Subdirectories to compare
        subdirs = ["content", "layouts"]
        for subdir in subdirs:
            g_dir = os.path.join(golden_path, subdir)
            o_dir = os.path.join(output_path, subdir)
            if not os.path.exists(g_dir):
                logger.warning(f"[WARNING] Golden dir missing: {g_dir}")
                return VerifyResult.VERIFIER_FAIL
            if not os.path.exists(o_dir):
                logger.warning(f"[WARNING] Output dir missing: {o_dir}")
                return VerifyResult.NO_OUTPUT
            if not self._compare_dirs(g_dir, o_dir, self.ignore_list):
                return VerifyResult.FAIL
        return VerifyResult.PASS

    def _compare_dirs(self, dir1, dir2, ignore_list):
        # Recursively compare two directories, including structure and file content, supporting ignore list
        for root, dirs, files in os.walk(dir1):
            rel_root = os.path.relpath(root, dir1)
            compare_root2 = os.path.join(dir2, rel_root)
            # Check directory structure
            dirs1 = set([d for d in dirs if d not in ignore_list])
            files1 = set([f for f in files if f not in ignore_list])
            if not os.path.exists(compare_root2):
                logger.info(f"[DIFF] Missing dir in output: {compare_root2}")
                return False
            dirs2 = set([d for d in os.listdir(compare_root2) if os.path.isdir(os.path.join(compare_root2, d)) and d not in ignore_list])
            files2 = set([f for f in os.listdir(compare_root2) if os.path.isfile(os.path.join(compare_root2, f)) and f not in ignore_list])
            # Directory differences
            only_in_1 = dirs1 - dirs2
            only_in_2 = dirs2 - dirs1
            if only_in_1:
                for d in only_in_1:
                    logger.info(f"[DIFF] Dir only in golden: {os.path.join(root, d)}")
                return False
            if only_in_2:
                for d in only_in_2:
                    logger.info(f"[DIFF] Dir only in output: {os.path.join(compare_root2, d)}")
                return False
            # File differences
            only_in_1f = files1 - files2
            only_in_2f = files2 - files1
            if only_in_1f:
                for f in only_in_1f:
                    logger.info(f"[DIFF] File only in golden: {os.path.join(root, f)}")
                return False
            if only_in_2f:
                for f in only_in_2f:
                    logger.info(f"[DIFF] File only in output: {os.path.join(compare_root2, f)}")
                return False
            # File content comparison
            for f in files1:
                file1 = os.path.join(root, f)
                file2 = os.path.join(compare_root2, f)
                # Special handling for lepus_report/content/_index.md
                if f == '_index.md' and os.path.basename(root) == 'content':
                    if not self._compare_index_md(file1, file2):
                        return False
                else:
                    if not filecmp.cmp(file1, file2, shallow=False):
                        logger.info(f"[DIFF] File content differs: {file1} <-> {file2}")
                        return False
        return True

    def _compare_index_md(self, file1, file2):
        """
        Compare two _index.md files, ignoring lines starting with 'Update Time:'.
        Returns True if files are equal except for 'Update Time:' lines, else False.
        """
        try:
            with open(file1, 'r', encoding='utf-8') as f1, open(file2, 'r', encoding='utf-8') as f2:
                lines1 = [line for line in f1 if 'Update Time:' not in line]
                lines2 = [line for line in f2 if 'Update Time:' not in line]
            if lines1 == lines2:
                return True
            else:
                logger.info(f"[DIFF] _index.md differs except for Update Time: {file1} <-> {file2}")
                return False
        except Exception as e:
            logger.error(f"Exception comparing _index.md: {file1} <-> {file2}: {e}")
            return False