import os
import json
import threading
from datetime import datetime, timezone
from typing import Dict, List

from util.singleton import Singleton
from util.basic_utils import logger
from plugin.run_info import RunInfo


class MetadataWriter(Singleton):
    """Thread-safe singleton that writes run_record.json incrementally after each task."""

    def __init__(self, output_dir: str, job_id, job_name: str):
        self._output_dir = output_dir
        self._job_id = job_id
        self._job_name = job_name
        self._lock = threading.Lock()
        self._record_path = os.path.join(output_dir, "run_record.json")
        self._initialized = True

    def append_task(self, result_packet) -> None:
        """Append a task entry to run_record.json. Thread-safe via lock."""
        with self._lock:
            try:
                record = self._read_or_init()
                task_entry = self._build_task_entry(result_packet)
                record["tasks"].append(task_entry)
                record["run"]["written_at"] = datetime.now(timezone.utc).isoformat()
                self._write_atomic(record)
            except Exception as e:
                logger.error(f"[ERROR] MetadataWriter.append_task failed: {e}")

    def _read_or_init(self) -> dict:
        """Read existing run_record.json or create initial structure."""
        if os.path.exists(self._record_path):
            with open(self._record_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {
            "run": {
                "job_id": str(self._job_id),
                "job_name": self._job_name,
                "output_dir": self._output_dir,
                "written_at": datetime.now(timezone.utc).isoformat(),
            },
            "tasks": [],
        }

    def _write_atomic(self, record: dict) -> None:
        """Write JSON to a temp file then atomically replace."""
        tmp_path = self._record_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self._record_path)

    def _build_task_entry(self, result_packet) -> dict:
        """Build a task entry dict from a ResultPacket."""
        task = result_packet.task
        has_exception = hasattr(result_packet, "exception") and result_packet.exception is not None
        status = "failed" if has_exception else "success"
        error = str(result_packet.exception) if has_exception else None

        content_url = ""
        if hasattr(result_packet, "content_name"):
            content_url = result_packet.content_name

        device = task.device if hasattr(task, "device") else None

        workspace_path = result_packet.workspace.absolute_path if result_packet.workspace else None
        controller = result_packet.controller
        hugo_root = controller.hugo_root if controller else None
        hugo_rel = os.path.relpath(hugo_root, workspace_path) if (hugo_root and workspace_path) else hugo_root

        entry = {
            "task_name": task.get_hashed_task_name(),
            "workspace": workspace_path,
            "platform": task.platform.value,
            "execution_mode": task.execution_mode,
            "content_url": content_url,
            "status": status,
            "error": error,
            "device": {
                "name": device.get_device_name() if device else "(N/A)",
                "gpu_model": device.get_gpu_model() if device else "(N/A)",
                "ddk_version": device.get_ddk_version() if device else "(N/A)",
            },
            "verify_result": self._serialize_verify_result(result_packet.verify_result),
            "output_files": self._serialize_output_files(result_packet.file_bundle, workspace_path),
            "report": {
                "hugo_content_dir": hugo_rel,
            },
            "plugin_details": self._serialize_plugin_details(task.get_run_info_dict()),
        }
        return entry

    @staticmethod
    def _serialize_output_files(file_bundle, workspace_path: str = None) -> dict:
        """Map {pattern.flag: [relative_path, ...]} from file_bundle.bundle (paths relative to workspace)."""
        if file_bundle is None:
            return {}
        bundle = file_bundle.bundle
        if not bundle:
            return {}
        result = {}
        for pattern, files in bundle.items():
            if workspace_path:
                result[pattern.flag] = [os.path.relpath(f.absolute_path, workspace_path) for f in files]
            else:
                result[pattern.flag] = [f.absolute_path for f in files]
        return result

    @staticmethod
    def _serialize_plugin_details(run_info_dict: Dict) -> dict:
        """For each plugin's RunInfo subclass, reflect fields not present in base RunInfo."""
        if not run_info_dict:
            return {}
        base_fields = set(RunInfo.__annotations__.keys())
        details = {}
        for plugin, run_info in run_info_dict.items():
            plugin_name = plugin.get_plugin_name()
            plugin_fields = {}
            for attr in type(run_info).__annotations__:
                if attr not in base_fields:
                    value = getattr(run_info, f"_{attr}", None)
                    plugin_fields[attr] = value
            if plugin_fields:
                details[plugin_name] = plugin_fields
        return details

    @staticmethod
    def _serialize_verify_result(verify_result) -> dict:
        """Serialize the verify result dict (pass/fail per check)."""
        if not verify_result:
            return {}
        return dict(verify_result)
