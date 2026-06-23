import os
import subprocess
import requests
from file_ops.file import Directory
from file_ops.file_manager import FileManager
from util.constants import ConfigKey
from util.basic_utils import logger


class HugoBuildHelper:
    """Centralized Hugo build utilities for report generation.
    
    This class provides static methods for common Hugo build operations
    to be used by both ReportBuilder and deploy_report_server.
    """

    @staticmethod
    def get_baseurl_with_jobid(job_id: str, base_url: str = None) -> str:
        """Generate base URL with job ID.
        
        Args:
            job_id: The job ID to append to base URL
            base_url: Optional base URL; if None, uses default
            
        Returns:
            Full URL with job ID appended
        """
        if base_url is None:
            base_url = "http://localhost:1313/lepus/report/"
        
        if not base_url.endswith("/"):
            base_url += "/"
        
        return f"{base_url}{job_id}/"

    @staticmethod
    def run_hugo_build(hugo_bin: str, hugo_root: str) -> subprocess.CompletedProcess:
        """Execute Hugo build.
        
        Args:
            hugo_bin: Path to Hugo binary
            hugo_root: Root directory of Hugo site
            
        Returns:
            CompletedProcess result from subprocess.run
        """
        if not hugo_bin:
            logger.error('[ERROR] "hugo_bin" not found.')
            return None
        
        result = subprocess.run(
            [f"{hugo_bin}", "build"],
            cwd=hugo_root,
            capture_output=True,
            text=True
        )
        
        if result.returncode != 0:
            logger.error(
                f"[ERROR] Report build failed.\nStdout: {result.stdout}\nStderr: {result.stderr}"
            )
        
        return result

    @staticmethod
    def create_symlink(hugo_root: str, output_link_path: str = None) -> None:
        """Create symlink from Hugo output to job output directory.
        
        Args:
            hugo_root: Root directory of Hugo site (source)
            output_link_path: Optional path for symlink; if None, uses default job output path
            
        Raises:
            RuntimeError: If target exists but is not a symbolic link
        """
        if output_link_path is None:
            output_link_path = os.path.join(
                FileManager.instance(FileManager).get_output_entry_path(),
                "lepus_report"
            )
        
        if os.path.lexists(output_link_path):
            if os.path.isdir(output_link_path) and not os.path.islink(output_link_path):
                raise RuntimeError(
                    f"[ERROR] {output_link_path} is not a symbolic link, please remove it manually."
                )
            os.remove(output_link_path)
        
        rel_target = os.path.relpath(hugo_root, os.path.dirname(output_link_path))
        os.symlink(rel_target, output_link_path)

    @staticmethod
    def check_remote_report_url(baseurl_with_jobid: str) -> bool:
        """Verify that remote report URL is accessible.
        
        Args:
            baseurl_with_jobid: Full URL to check
            
        Returns:
            True if URL is accessible, False otherwise
        """
        try:
            resp = requests.get(baseurl_with_jobid, timeout=2)
            if resp.status_code == 200:
                logger.info(f'[INFO] Report is built and can be accessed at: {baseurl_with_jobid}')
                return True
            else:
                logger.error(
                    f"[ERROR] Remote report url {baseurl_with_jobid} is not available "
                    f"(status {resp.status_code}), please consider using local mode."
                )
                return False
        except Exception as e:
            logger.error(
                f"[ERROR] Remote report url {baseurl_with_jobid} is not available ({e}), "
                f"please consider using local mode."
            )
            return False
