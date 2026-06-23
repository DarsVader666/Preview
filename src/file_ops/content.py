import os
import time
import subprocess
import shutil
from typing import List, Dict, Tuple
from file_ops.file import *
from util.basic_utils import logger
from util.app_argument import *

class Content(GenericFile):
    def __init__(self, 
                 local_trace_file_path : str, 
                 content_name : str, 
                 target_frames : List[int],
                 content_information : Dict, 
                 gid_lists : List[Dict[str, int]], 
                 content_warning : bool,
                 frame_selection_tags : Dict[int, List[str]],
                 tags : List[str] = None):
        super().__init__(local_trace_file_path)
        self.content_name = content_name
        self.target_frames = target_frames
        self.content_information = content_information if content_information else {}
        self.gid_lists = gid_lists if gid_lists else []
        self.content_warning = content_warning
        self.frame_selection_tags = frame_selection_tags
        self.tags = tags if tags else []

    def create(self, trace_file_src : str, max_retries=5):
        if self.exist():
            return True
        os.makedirs(self.get_parent_dir(), exist_ok=True)
        # Standard
        if "http" in trace_file_src or "https" in trace_file_src:
            logger.info(f"[INFO] Start Downloading {trace_file_src} to {self.absolute_path}...")
            for attempt in range(max_retries):
                try:
                    subprocess.run(['wget', trace_file_src, '-O', self.absolute_path, '--quiet'], check=True)
                    return True
                except subprocess.CalledProcessError:
                    logger.warning(f'[WARNING] Retry {attempt + 1}/{max_retries} failed for {self.content_name}.')
                    time.sleep(5)
            if self.exist():
                self.remove()
            return False
        # Custom
        else:
            logger.info(f"[INFO] Start Copy file {trace_file_src} to {self.absolute_path}...")
            try:
                shutil.copy(trace_file_src, self.absolute_path)
                return True
            except FileNotFoundError as e:
                logger.error(f'[ERROR] The trace file source {trace_file_src} not found.')
                return False
            except IOError as e:
                logger.error(f'[ERROR] Copy trace file of {self.content_name} with error {e}.')
                return False
    
    def has_target_frame(self, target_frame : int):
        return target_frame in self.target_frames
    
    # TODO
    def has_gid_list(self, target_gid_list : Dict[str, int]):
        for gid_list in self.gid_lists:
            if "begin_gid" not in gid_list:
                return False
            if gid_list["begin_gid"] == target_gid_list["begin_gid"] and gid_list["end_gid"] == target_gid_list["end_gid"]:
                return True
        return False
    
    def read_information_args(self, args_key : str) -> Tuple[AppArgument, AppArgument]:
        addition_args, exclusion_args = AppArgument(''), AppArgument('')
        if args_key in self.content_information:
            add_args_dict = self.content_information[args_key]["more"] if "more" in self.content_information[args_key] else {}
            for key, value in add_args_dict.items():
                addition_args[f'-{key}'] = value
            exec_args_dict = self.content_information[args_key]["exclude"] if "exclude" in self.content_information[args_key] else {}
            for key, value in exec_args_dict.items():
                exclusion_args[f'-{key}'] = value
        return addition_args, exclusion_args

    def get_tier(self) -> str:
        return str(self.content_information['tier'])
    
    def get_priority(self) -> str:
        return str(self.content_information['priority'])
    
    def get_tags(self, target_frame : int) -> List[str]:
        if target_frame in self.frame_selection_tags:
            return self.frame_selection_tags[target_frame]
        elif self.frame_selection_tags:
            logger.warning("[WARNING] The specified content tags for the target frame are missing or undefined.")
        return []
    
    def get_fiter_tags(self, target_frame : int, pattern : str) -> List[str]:
        if target_frame in self.frame_selection_tags:
            return [tag for tag in self.frame_selection_tags[target_frame] if pattern in tag]
        elif self.frame_selection_tags:
            logger.warning("[WARNING] The specified content tags for the target frame are missing or undefined.")
        return []

    def print(self):
        logger.info(f"[DEBUG] Content name :{self.content_name}, Target frames: {self.target_frames}, Content Information: {self.content_information}, GID list {self.gid_lists}")
    
    def is_optimized(self):
        content_url = os.path.join(self.content_name, self.get_file_name())
        return "opt" in content_url
    
    def is_rq_or_rtp(self) -> bool:
        content_url = os.path.join(self.content_name, self.get_file_name())
        if "rtp" in content_url or "rq" in content_url:
            return True
        if "ray_query" in self.tags or "RT_tracking" in self.tags or "ray_tracing_pipeline" in self.tags:
            return True
        return False