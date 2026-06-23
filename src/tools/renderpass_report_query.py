import os
import re
import json
import glob
import argparse


class RenderpassReportQuery:
    def __init__(self):
        service_home = os.path.realpath(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        self.args = self._parse_args()
        content_type = self._query_content_type(service_home)
        renderpass_report_path = self._query_renderpass_report_path(service_home, content_type)
        print(renderpass_report_path)
    
    def _parse_args(self):
        parser = argparse.ArgumentParser(description="Golden File Updater")
        parser.add_argument('--build-number',  required=True, type=str, help='The build number of job.')
        parser.add_argument('--content-url',  required=True, type=str, help='The content url.')
        args = parser.parse_args()
        return args

    def _query_renderpass_report_path(self, service_home, content_type):
        output_entry_path = self._query_output_entry_path(service_home)
        workspace_home_path = os.path.join(output_entry_path, self.args.build_number, self.args.content_url)
        workspace_dir_pattern = "*CoreAnalyzer_static*" if content_type == "vktrace" else "*CoreAnalyzer_layer*"
        workspace_paths = glob.glob(os.path.join(workspace_home_path, workspace_dir_pattern))
        if len(workspace_paths) <= 0:
            print(f"[ERROR] Can not search workspace in directory {workspace_home_path}.")
            exit(1)
        max_num = 0
        workspace_path = ""
        for path in workspace_paths:
            if os.path.isdir(path):
                match = re.match(r'run_(\d+).*', os.path.basename(path))
                if match:
                    num = int(match.group(1))
                    max_num, workspace_path = (num, path) if num > max_num else (max_num, workspace_path)
            else:
                continue
        if not workspace_path:
            print(f"[ERROR] Can not search workspace in directory {workspace_home_path}.")
            exit(1)
        pattern = "rp_graph.*.json"
        files = glob.glob(os.path.join(workspace_path, pattern))
        if len(files) > 1:
            print(f"[ERROR] More than one rp_graph.json in directory {workspace_path}.")
            exit(1)
        if len(files) < 1:
            print(f"[ERROR] Can not search rp_graph.json in directory {workspace_path}.")
            exit(1) 
        return files[0]
    
    def _query_output_entry_path(self, service_home) -> str:
        env_config_path = os.path.join(service_home, "configs", "env_config.json")
        with open(env_config_path, 'r', encoding='utf-8') as file:
            env_config = json.load(file)
        output_entry_path = env_config["output_file_entry"]
        if not output_entry_path:
            print(f"[ERROR] Can not search output_file_entry in env_config.json.")
            exit(1)
        return os.path.join(output_entry_path, "service")
    
    def _query_content_type(self, service_home) -> str:
        content_name = self.args.content_url
        content_list_path = os.path.join(service_home, "configs", "content_list.json")
        with open(content_list_path, 'r', encoding='utf-8') as file:
            content_list = json.load(file)
        content_json = next((content for content in content_list["content_selection"] if content["name"] == content_name), None)
        if content_json is not None:
            remote_url = content_json["trace_file"].split('trace_repository/')[-1]
            return os.path.splitext(remote_url)[-1][1:]
        else:
            content_list_path = os.path.join(service_home, "configs", "custom_content_list.json")
            with open(content_list_path, 'r', encoding='utf-8') as file:
                content_list = json.load(file)
            content_json = next((content for content in content_list if content["name"] == content_name), None)
            if content_json is not None:
                remote_url = content_json["trace_file"]
                return os.path.splitext(remote_url)[-1][1:]
        print(f"[ERROR] Content url {content_name} does not exist in content_list.json.")
        exit(1)

if __name__ == "__main__":
    rp_query = RenderpassReportQuery()
    