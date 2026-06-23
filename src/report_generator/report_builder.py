import os

from file_ops.file import Directory, JsonFile
from file_ops.file_manager import FileManager
from report_generator.deploy_report_server import serve_report_with_nginx
from report_generator.hugo_controller import HugoController
from report_generator.hugo_build_helper import HugoBuildHelper
from util.constants import ConfigKey
from util.basic_utils import logger


class ReportBuildError(RuntimeError):
    pass


class ReportBuilder():
    def __init__(self, controller: HugoController, env_config: JsonFile, is_serve: bool=False, create_symlink: bool=True):
        self.controller = controller
        self.env_config = env_config
        self.is_serve = is_serve
        self.create_symlink = create_symlink

    def run(self):
        if not os.path.exists(self.controller.hugo_root):
            message = f"[ERROR] Hugo entry directory does not exist: {self.controller.hugo_root}"
            logger.error(message)
            raise FileNotFoundError(message)

        try:
            deployment_mode = self.env_config.content.get(ConfigKey.REPORT_DEPLOYMENT_MODE.value, "local")
            job_id = FileManager.instance(FileManager).job_id
            baseurl_with_jobid = self._get_baseurl_with_jobid(job_id)
            output_file_entry = self.env_config.content.get(ConfigKey.SERVICE_OUTPUT_FILE_ENTRY.value)
            self.controller.update_base_url(baseurl_with_jobid)
            result = self._run_hugo_build()
            if result is None:
                raise ReportBuildError("[ERROR] Hugo build did not start.")
            if result.returncode != 0:
                raise ReportBuildError(f"[ERROR] Hugo build failed with exit code {result.returncode}.")
            logger.info(f"[INFO] Report build completed successfully at {self.controller.hugo_root}")

            if self.create_symlink:
                self._create_symlink()

            if deployment_mode == "local":
                if self.is_serve and result and result.returncode == 0:
                    logger.info(f'[INFO] Starting local report server targeting the path {os.path.join(FileManager.instance(FileManager).get_output_entry_path(), "lepus_report")}')
                    try:
                        logger.info(f"\033[92m[INFO] Access report at: {baseurl_with_jobid}\033[0m")
                        serve_report_with_nginx(self.env_config.content[ConfigKey.REPORT_BASEURL.value], output_file_entry)
                        logger.info("[INFO] Report server exited.")
                    except Exception as e:
                        logger.error(f"[ERROR] Exception while running Hugo server: {e}")
                else:
                    logger.info(f'[INFO] Run \033[92m"./lepus_runtime_docker.sh --image-name lepus_runtime_service_dev run --volumes {output_file_entry} --command \'python src/report_generator/deploy_report_server.py serve\'"\033[0m to serve the report and access it at \033[92m{baseurl_with_jobid}\033[0m.')
            else:
                self._check_remote_report_url(baseurl_with_jobid)
        except Exception as e:
            logger.error(f"[ERROR] Exception during report build: {e}")
            raise

    def _get_baseurl_with_jobid(self, job_id):
        default_baseurl = "http://localhost:1313/lepus/report/"
        base_url = self.env_config.content.get(ConfigKey.REPORT_BASEURL.value, default_baseurl)
        return HugoBuildHelper.get_baseurl_with_jobid(job_id, base_url)

    def _run_hugo_build(self):
        hugo_bin = self.env_config.content.get(ConfigKey.HUGO_BIN.value)
        return HugoBuildHelper.run_hugo_build(hugo_bin, self.controller.hugo_root)

    def _create_symlink(self):
        HugoBuildHelper.create_symlink(self.controller.hugo_root)

    def _check_remote_report_url(self, baseurl_with_jobid):
        HugoBuildHelper.check_remote_report_url(baseurl_with_jobid)
