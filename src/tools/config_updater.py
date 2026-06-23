import json
import sys
import socket
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from util.constants import ConfigKey

lepus_service_config_path = sys.argv[2]

if os.path.exists(lepus_service_config_path) and os.path.getsize(lepus_service_config_path) > 0:
    with open(lepus_service_config_path, "r") as service_config_file:
        lepus_service_config = json.load(service_config_file)
else:
    lepus_service_config = {}

deploy_config_path = sys.argv[1]

with open(deploy_config_path, "r") as deploy_config_file:
    deploy_config = json.load(deploy_config_file)

service_home_path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
lepus_home_path = os.path.join(service_home_path, "lepus")

def get_service_home_abspath(path):
    if not os.path.isabs(path):
        return os.path.abspath(os.path.join(service_home_path, path))
    return path

lepus_service_config[ConfigKey.CUSTOM_CONTENT_REPO.value] = get_service_home_abspath(deploy_config["custom_content_repo"])
# lepus_service_config[ConfigKey.STANDARD_CONTENT_REPO.value] = "https://mpg-ppa-es-1.euhpc.arm.com/trace_repository/"
lepus_service_config[ConfigKey.STANDARD_CONTENT_REPO.value] = "https://mpg-ppa.euhpc.arm.com/trace_repository/"
lepus_service_config[ConfigKey.TRACE_FILE_ENTRY.value] = get_service_home_abspath(deploy_config["standard_content_repo"])
lepus_service_config[ConfigKey.STANDARD_CONTENT_LIST_FILE_PATH.value] = os.path.join(service_home_path, "configs", "content_list.json")
lepus_service_config[ConfigKey.CUSTOM_CONTENT_LIST_FILE_PATH.value] = os.path.join(service_home_path, "configs", "custom_content_list.json")
lepus_service_config[ConfigKey.CONTENT_GIDS_FILE_PATH.value] = os.path.join(service_home_path, "configs", "content_slice_target_gids.json")
lepus_service_config[ConfigKey.CONTENT_INFORMATION_FILE_PATH.value] = os.path.join(service_home_path, "configs", "content_information.json")
lepus_service_config[ConfigKey.SERVICE_OUTPUT_FILE_ENTRY.value] = get_service_home_abspath(deploy_config["output_entry_path"])
lepus_service_config[ConfigKey.ARCHIVE_FILE_ENTRY.value] = get_service_home_abspath(os.path.join(deploy_config["output_entry_path"], "archives"))
lepus_service_config[ConfigKey.PIPELINE_CONFIG_ENTRY.value] = os.path.join(service_home_path, "configs", "pipelines")

release_entry_path = os.path.join(service_home_path, "release")
lepus_service_config[ConfigKey.LEPUS_HOME_ENTRY.value] = release_entry_path
lepus_service_config[ConfigKey.VKREPLAY_LINUX_BIN.value] = os.path.join(release_entry_path, "bin", "x64", "vkreplay")
lepus_service_config[ConfigKey.VKREPLAY_APK.value] = os.path.join(release_entry_path, "bin", "android", "vkreplay_lepus.apk")
lepus_service_config[ConfigKey.GFXR_LINUX_BIN.value] = os.path.join(release_entry_path, "bin", "x64", "gfxrecon-replay")
lepus_service_config[ConfigKey.GFXR_APK.value] = os.path.join(release_entry_path, "bin", "android", "gfxrecon-replay-lepus.apk")
lepus_service_config[ConfigKey.STATIC_ANALYZER_BIN.value] = os.path.join(release_entry_path, "bin", "x64", "lepus_static_analyzer")

disc_path = "/data20T0/jenkins_files"
lepus_service_config[ConfigKey.GOLDEN_FILE_ENTRY.value] = os.path.join(disc_path, "golden_files")

lepus_service_config[ConfigKey.HUGO_BIN.value] = os.path.join(release_entry_path, "bin", "x64", "hugo")
lepus_service_config[ConfigKey.REPORT_DEPLOYMENT_MODE.value] = "local"    # local or remote

# Determine report base URL using system hostname, fallback to localhost.
report_port = "1313"

hostname = None
try:
    # Use gethostname() only and append internal domain suffix when needed.
    hostname = socket.gethostname()
except Exception:
    hostname = None

if not hostname or hostname.strip() == "" or hostname == "localhost":
    host = "localhost"
else:
    # If hostname is single-label, append internal domain suffix '.arm.com'.
    if "." not in hostname:
        host = f"{hostname}.arm.com"
    else:
        host = hostname

lepus_service_config[ConfigKey.REPORT_BASEURL.value] = f"http://{host}:{report_port}/lepus/report/"

with open(lepus_service_config_path, "w") as service_config_file:
    json.dump(lepus_service_config, service_config_file, indent=4)