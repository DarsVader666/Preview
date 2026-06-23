import os
from util.singleton import *
from typing import List, Dict
from urllib.parse import urljoin
from file_ops.file import *
from file_ops.content import *
from file_ops.content_selector import *
from util.constants import *

class ContentManager(Singleton):
    def __init__(self, 
                 env_config : JsonFile, 
                 config_resouces : Dict[str, JsonFile]):
        self._trace_file_entry = Directory(env_config.content[ConfigKey.TRACE_FILE_ENTRY.value])
        self._trace_file_entry.create()
        self._local_trace_file_repo = Directory(env_config.content[ConfigKey.CUSTOM_CONTENT_REPO.value])
        if not self._local_trace_file_repo.exist():
            logger.warning(f"[WARNING] Local trace file repo does not exist.")
        self._remote_trace_file_repo = env_config.content[ConfigKey.STANDARD_CONTENT_REPO.value]
        self._custom_trace_file_entry = Directory(env_config.content[ConfigKey.CUSTOM_CONTENT_REPO.value])
        self._config_resources = config_resouces
        self._remote_content_list_json = config_resouces["standard_list_config"].content
        self._local_content_list_json = config_resouces["custom_list_config"].content
        self._content_gids_json = config_resouces["gid_config"].content
        self._content_information_json = config_resouces["information_config"].content
        self.content_list = {}

    def get_target_frames(self, content_name : str) -> List[int]:
        content_json = next((content for content in self._remote_content_list_json["content_selection"] if content["name"] == content_name), None)
        if content_json is not None:
            return [frame["frame"] for frame in content_json["frame_selection"]]
        content_json = next((content for content in self._local_content_list_json if content["name"] == content_name), None)
        if content_json is not None:
            return [content_json["frame_range"][0]]
        logger.warning(f"[WARNING] Content {content_name} does not exist in {self._config_resources['standard_list_config'].path} and {self._config_resources['custom_list_config'].path}.")
        return []

    def get_gid_list(self, content_name : str):
        if content_name not in self._content_gids_json:
            logger.warning(f"[WARNING] Content {content_name} does not have gid list.")
            return None
        return self._content_gids_json[content_name]

    def get_information(self, content_name : str):
        if content_name not in self._content_information_json:
            logger.warning(f"[WARNING] Content {content_name} does not have information.")
            return None
        return self._content_information_json[content_name]
        
    def generate_content_list(self, content_selector : ContentSelector):
        for content_name in content_selector.filter_content():
            content_json = next((content for content in self._remote_content_list_json["content_selection"] if content["name"] == content_name), None)
            # Standard Content list
            if content_json is not None:
                # require frame_selection for standard content; error if missing
                if "frame_selection" not in content_json or not content_json["frame_selection"]:
                    logger.error(f"[ERROR] Standard content {content_name} missing frame_selection; this is required.")
                    continue
                trace_file_entry = os.path.join(self._trace_file_entry.absolute_path, content_name, os.path.basename(content_json["trace_file"]))
                remote_url = content_json["trace_file"].split('trace_repository/')[-1]
                frame_selection_tags = {}
                target_frames = []
                for frame in content_json["frame_selection"]:
                    target_frames.append(frame["frame"])
                    if "tags" in frame:
                        frame_selection_tags[frame["frame"]] = frame["tags"]
                # do not use 'warning' flag; content_warning set to False by default
                content = Content(trace_file_entry, content_name, target_frames, self.get_information(content_name), self.get_gid_list(content_name), False, frame_selection_tags, content_json.get("tags", []))
                self.content_list[content_name] = content
                trace_file_src = urljoin(self._remote_trace_file_repo, remote_url)
                content.create(trace_file_src)
                continue
            # Custom Content list
            content_json = next((content for content in self._local_content_list_json if content["name"] == content_name), None)
            if content_json is not None:
                # For custom content, frame_range is optional. If missing, create Content with empty target_frames
                trace_file_entry = os.path.join(self._trace_file_entry.absolute_path, content_name, os.path.basename(content_json["trace_file"]))
                if "frame_range" in content_json and content_json["frame_range"]:
                    target_frames = [content_json["frame_range"][0]]
                else:
                    target_frames = []
                content = Content(trace_file_entry, content_name, target_frames, self.get_information(content_name), self.get_gid_list(content_name), False, [])
                self.content_list[content_name] = content
                trace_file_src = os.path.join(self._local_trace_file_repo.absolute_path, content.content_name, os.path.basename(content_json["trace_file"]))
                trace_file_src = os.path.join(self._local_trace_file_repo.absolute_path, os.path.basename(content_json["trace_file"])) if not os.path.exists(trace_file_src) else trace_file_src
                content.create(trace_file_src)
                continue
            logger.info(f"[INFO] Start to searching custom content entry {self._custom_trace_file_entry.absolute_path}.")
            # Custom Content Entry
            custom_trace_files = self.search_custom_trace_files(content_name)
            if len(custom_trace_files) > 1:
                logger.error(f"[ERROR] Both {content_name}.vktrace and {content_name}.gfxr in {self._local_trace_file_repo.absolute_path}. Please explicitly specify the content_url.")
                exit(1)
            if len(custom_trace_files) < 1:
                logger.error(f"[ERROR] The custom content {content_name} can not be found in {self._local_trace_file_repo.absolute_path}.")
                exit(1)
            custom_trace_file = custom_trace_files[0]
            content = Content(custom_trace_file, content_name, [], {}, [], False, [])
            self.content_list[content_name] = content
            content.create(custom_trace_file)
        return self.content_list
    
    def search_custom_trace_files(self, content_name : str) -> List[str]:
        trace_file_path = self._custom_trace_file_entry.join(content_name)
        if trace_file_path.endswith(".vktrace") or trace_file_path.endswith(".gfxr"):
            return [trace_file_path] if os.path.exists(trace_file_path) else []
        existed_trace_files = glob.glob(self._custom_trace_file_entry.join("*.vktrace"))
        existed_trace_files.extend(glob.glob(self._custom_trace_file_entry.join("*.gfxr")))
        result_file_paths = []
        if trace_file_path + ".vktrace" in existed_trace_files:
            result_file_paths.append(trace_file_path + ".vktrace")
        if trace_file_path + ".gfxr" in existed_trace_files:
            result_file_paths.append(trace_file_path + ".gfxr") 
        return result_file_paths
        
    def get_tier_contents(self, tier : int):
        return [content for content in self.content_list.values() if ('tier' in content.content_information and str(content.content_information['tier']) == str(tier))]

    def print_content_list(self):
        logger.info(f"[CONTENT LIST] <total count>: {len(self.content_list)}")
        for index, content in enumerate(self.content_list):
            logger.info(f"[CONTENT LIST]: index {str(index)}, content name: {content.content_name}")

    def parse_content_type(self, content_name: str) -> str:
        def get_content_type(url):
            if "gfxr" in url:
                return "gfxr"
            elif "vktrace" in url:
                return "vktrace"
            else:
                return ""
        # Standard Content
        content_json = next((content for content in self._remote_content_list_json["content_selection"] if content["name"] == content_name), None)
        if content_json is not None:
            remote_url = content_json["trace_file"].split('trace_repository/')[-1]
            content_type = os.path.basename(remote_url).split(".")[-1]
            return get_content_type(content_type)
        # Custom Content
        custom_trace_files = self.search_custom_trace_files(content_name)
        if len(custom_trace_files) != 1:
            if len(custom_trace_files) <= 0:
                logger.error(f"[ERROR] The custom content {content_name} can not be found in {self._local_trace_file_repo.absolute_path}.")
            elif len(custom_trace_files) > 1:
                logger.error(f"[ERROR] Both {content_name}.vktrace and {content_name}.gfxr in {self._local_trace_file_repo.absolute_path}. Please explicitly specify the content_url.")
            return ""
        else:
            return get_content_type(custom_trace_files[0])
