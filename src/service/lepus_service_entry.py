import os
import sys
import traceback


lepus_deploy_path = os.path.dirname(os.path.dirname(__file__))
if lepus_deploy_path not in sys.path:
    sys.path.append(os.path.join(lepus_deploy_path))
    sys.path.append(os.path.join(lepus_deploy_path, 'util'))

from report_generator.home_generator import DataDrivenHomePageGenerator
from report_generator.home_parser import HomeDataParser
from report_generator.report_builder import ReportBuilder
from report_generator.report_merger import ReportMerger
from service.service_argument_parser import *
from util.constants import *
from util.device_manager import *
from util.archiver import *
from util.run_record_writer import MetadataWriter
from plugin import *
from plugin.core_analyzer_merge_rules import CORE_ANALYZER_STATIC_LAYER
from task.task_manager import *
from task.task_factory_manager import *
from file_ops.file import *

class LepusServiceEntry:
    def __init__(self, service_home_path : str):
        self._env_config = JsonFile(os.path.join(service_home_path, "configs", "env_config.json"))
        self._prepare(service_home_path)
  
    def run(self):
        try:
            logger.info(f"[INFO] Start to run lepus test.")
            logger.info(f"[INFO] Environment config path: {self._env_config.absolute_path}")
            logger.info(f"[INFO] build number: {self._job_id}")
            result_packets = self._task_manager.run(self._args_parser['ai'])
            if not result_packets:
                logger.info(f"[INFO] No task completed — skipping archiving and report generation.")
            else:
                self.check_result(result_packets)
                if not self._args_parser['skip_archive']:
                    self.archive()
                self.generate_report(result_packets)
        
        finally:
            # Ensure device cleanup always happens, even if exceptions occur
            logger.info("[INFO] Unregister devices...")
            try:
                self._device_manager.unregister_remote_device()
                logger.info("[INFO] Device unregister completed successfully.")
            except Exception as e:
                logger.error(f"[ERROR] Failed to unregister remote devices: {e}")
                logger.error(f"[ERROR] Traceback: {traceback.format_exc()}")
            
    def _prepare(self, service_home_path : str):
        # File Init
        self._lepus_home = Directory(self._env_config[ConfigKey.LEPUS_HOME_ENTRY.value])
        if not self._lepus_home.exist():
            logger.error(f"[ERROR] Lepus home {self._lepus_home.absolute_path} does not exist, you should build lepus before testing.")
            exit(-1)
        # Plugin Manager
        self._plugin_manager = PluginManager.instance(PluginManager, self._env_config[ConfigKey.LEPUS_HOME_ENTRY.value])
        # Content Manager
        content_configs = {
            "standard_list_config" : JsonFile(self._env_config[ConfigKey.STANDARD_CONTENT_LIST_FILE_PATH.value]),
            "custom_list_config" : JsonFile(self._env_config[ConfigKey.CUSTOM_CONTENT_LIST_FILE_PATH.value]),
            "information_config" : JsonFile(self._env_config[ConfigKey.CONTENT_INFORMATION_FILE_PATH.value]),
            "gid_config" : JsonFile(self._env_config[ConfigKey.CONTENT_GIDS_FILE_PATH.value]),
        }
        self._content_manager = ContentManager.instance(ContentManager, self._env_config, content_configs)
        # Service ArgParser
        self._args_parser = ServiceArgumentParser(service_home_path, "Lepus Service Entry")
        self._job_id = self._args_parser['build_number']
        self._job_name = SERVICE.SERVICE.value
        # File Manager
        output_home_path = self._env_config[ConfigKey.SERVICE_OUTPUT_FILE_ENTRY.value]
        self._file_manager = FileManager.instance(FileManager, output_home_path, self._job_name, self._job_id)
        # Set logger output
        logger_output_file = LogFile(os.path.join(self._file_manager.get_output_entry_path(), "logger_output.log"))
        logger_file_handler = logging.FileHandler(logger_output_file.absolute_path)
        logger.addHandler(logger_file_handler)
        # Device Manager
        platform = next((instance for name, instance in Platform.__members__.items() if instance.value == self._args_parser['platform']), None)
        self._device_manager = DeviceManager.instance(DeviceManager, self._env_config, self._args_parser['devices'] if len(self._args_parser['devices']) > 0 else None, self._args_parser["hostnames"], self._args_parser['app_envs'], skip_battery_check=self._args_parser['skip_battery_check'])
        # Task Manager
        task_factory_manager = TaskFactoryManager(self._lepus_home, self._env_config)
        if self._args_parser["merged"]:
            self._mode = "merged"
        elif self._args_parser["static"]:
            self._mode = "static_analyzer"
        elif self._args_parser['vulkan_app']:
            self._mode = "binary"
        else:
            self._mode = "layer"

        task_factory = task_factory_manager.create_service_factory(platform, self._args_parser['plugin_args'], self._args_parser['app_args'], self._args_parser['app_envs'], self._mode, self._args_parser['content_url'], self._args_parser['vulkan_app'])
        self._task_manager = TaskManager(task_factory)
        # MetadataWriter
        self._metadata_writer = MetadataWriter.instance(MetadataWriter, self._file_manager.get_output_entry_path(), self._job_id, self._job_name)

    def archive(self):
        output_entry_path = self._file_manager.get_output_entry_path()
        logger.info(f"[INFO] Start to archive the outputs in {output_entry_path}.")
        archiver = ServicesArchiver(output_entry_path, self._env_config['archive_file_entry'])
        archiver.archive('outputs', 'report.html')
        logger.info(f"[INFO] Lepus service job done. View the file report.html at {output_entry_path} for detail.")

    def generate_report(self, result_packets: List[ResultPacket]):
        logger.info("[INFO] Start to generate report.")
        if self._mode == "merged":
            static_rp = next((rp for rp in result_packets if rp.task.execution_mode == "static_analyzer"), None)
            layer_rp = next((rp for rp in result_packets if rp.task.execution_mode == "layer"), None)
            if static_rp and layer_rp:
                merger = ReportMerger(CORE_ANALYZER_STATIC_LAYER)
                merged_rp = merger.merge(static_rp, layer_rp)
                result_packets = [merged_rp]
            else:
                logger.warning("[WARNING] Merged mode: could not find both static and layer result packets; falling back to first available packet.")
                result_packets = [rp for rp in result_packets if rp is not None]
        home_generator = DataDrivenHomePageGenerator(HomeDataParser(result_packets))
        home_page = home_generator.generate_home_page()
        result_packets[0].controller.save_page_block(home_page)
        builder = ReportBuilder(result_packets[0].controller, self._env_config, self._args_parser["serve"])
        builder.run()

    def check_result(self, result_packets : List[ResultPacket]):
        logger.info("[INFO] Start to check test contents verify result.")
        for result_packet in result_packets:
            verifiy_result = result_packet.verify_result
            filtered_result = { key : value for key, value in verifiy_result.items() if value is not None}
            if VerifyKey.SERVICE_CRASH_TEST.value in filtered_result.keys() and filtered_result[VerifyKey.SERVICE_CRASH_TEST.value] != VerifyResult.PASS.value:
                # In merged mode, a failing layer task is not fatal.
                # ReportMerger.merge() will fall back to static-only if layer data is absent.
                if self._mode == "merged" and getattr(result_packet.task, "execution_mode", None) == "layer":
                    logger.warning("[WARNING] Merged mode: layer task failed; merged report will use static data only (no snapshots).")
                    continue
                logger.error(f"[ERROR] Error happened while running task. Exception {result_packet.exception}.")
                logger.error(f"[ERROR] Error information {result_packet.format_exc}.")
                logger.info("[INFO] Test Failed.")
                exit(-1)
        logger.info("[INFO] All test contents verify pass.")

if __name__ == "__main__":
    service_home_path = os.path.dirname(lepus_deploy_path)
    lepus_job_entry = LepusServiceEntry(service_home_path)
    lepus_job_entry.run()
