from __future__ import annotations

import html
import os
import shutil
import tempfile
from dataclasses import dataclass
from typing import Any

from file_ops.content import Content
from file_ops.file import Directory, JsonFile
from file_ops.file_bundle import FileBundle
from file_ops.file_generator import PPMConvertor, ShaderCompressor, SymlinkGenerator
from file_ops.file_manager import FileManager
from file_ops.graph_generator import DependencyGraphGenerator
from pipeline.pipeline_stages import (
    StageGenerateDebugMarkerReport,
    StageGenerateFiles,
    StageGenerateFilesToReport,
    StageGenerateRenderpassReport,
    StageGenerateResourceFootprintReport,
    StageInitCoreAnalyzerReportParsers,
    StageInitFileBundle,
    StageInitReport,
    StageVaring,
)
from plugin.core_analyzer import (
    CoreAnalyzer,
    CoreAnalyzerFilePattern,
    CoreAnalyzerHugoFilePattern,
)
from plugin.core_analyzer_merge_rules import CORE_ANALYZER_STATIC_LAYER
from plugin.image_snapshot import ImageSnapshot, ImageSnapshotFilePattern
from plugin.plugin_manager import PluginManager
from report_generator.debug_marker_generator import DebugMarkerReportGenerator
from report_generator.debug_marker_parser import DebugMarkerParser
from report_generator.footprint_generator import FootprintPaths, ResourceFootprintReportGenerator
from report_generator.footprint_parser import ResourceFootprintParser
from report_generator.home_generator import DataDrivenHomePageGenerator
from report_generator.home_parser import HomeDataParser
from report_generator.hugo_build_helper import HugoBuildHelper
from report_generator.hugo_controller import HugoController
from report_generator.hugo_pattern import HUGO_DIR_NAME
from report_generator.renderpass_generator import RenderpassReportGenerator
from report_generator.renderpass_parser import RpResultDataParser
from report_generator.report_merger import ReportMerger
from task.task import TraceReplayTask
from util.basic_utils import logger
from util.constants import ConfigKey, FileType, Platform
from util.device import ResultPacket


DEFAULT_REPORT_BASE_URL_ROOT = "http://a015834.arm.com:9876/reports/"


@dataclass(frozen=True)
class CoreAnalyzerTaskRecord:
    task_name: str
    workspace_path: str
    execution_mode: str
    content_url: str
    trace_type: str
    target_frame: int
    status: str
    error: str | None
    device_name: str
    gpu_model: str
    ddk_version: str
    is_static: bool
    resource_footprint: bool
    command_dependency_chain: bool
    plugin_names: list[str]
    verify_result: dict[str, Any]

    @property
    def workspace_name(self) -> str:
        return os.path.basename(self.workspace_path.rstrip(os.sep))

    @property
    def content_dir(self) -> str:
        return os.path.dirname(self.workspace_path.rstrip(os.sep))

    @property
    def pair_key(self) -> tuple[str, int]:
        return (self.content_url, self.target_frame)


@dataclass
class PublishedReport:
    content_url: str
    plugins: str
    target_frame: int | str
    mode: str
    report_url: str | None
    status: str
    workspace: str
    task_name: str
    note: str


@dataclass
class StandaloneReport:
    record: CoreAnalyzerTaskRecord
    result_packet: "ResultPacket"
    report_url: str


class RecordedDevice:
    def __init__(self, name: str, gpu_model: str, ddk_version: str):
        self._name = name or "(N/A)"
        self._gpu_model = gpu_model or "(N/A)"
        self._ddk_version = ddk_version or "(N/A)"

    def get_device_name(self) -> str:
        return self._name

    def get_gpu_model(self) -> str:
        return self._gpu_model

    def get_ddk_version(self) -> str:
        return self._ddk_version


class RecordedContent:
    def __init__(self, content_name: str, trace_type: str):
        self.content_name = content_name
        self.type = FileType.get_file_type(trace_type)


class RecordedTask:
    def __init__(self, task_name: str, execution_mode: str, device: RecordedDevice):
        self.task_name = task_name
        self.execution_mode = execution_mode
        self.device = device
        self.ai = False


class OfflineResultPacket:
    def __init__(
        self,
        record: CoreAnalyzerTaskRecord,
        task: RecordedTask,
        workspace: Directory,
        run_info_dict: dict,
        file_bundle: FileBundle,
        report_bundle: FileBundle,
        controller: HugoController,
        rp_graph_data_parser: RpResultDataParser,
        footprint_parser: ResourceFootprintParser | None,
        debug_marker_parser: DebugMarkerParser | None,
    ):
        self.record = record
        self.task = task
        self.workspace = workspace
        self.content = RecordedContent(record.content_url, record.trace_type)
        self.content_name = record.content_url
        self.run_info_dict = run_info_dict
        self.file_bundle = file_bundle
        self.report_bundle = report_bundle
        self.controller = controller
        self.rp_graph_data_parser = rp_graph_data_parser
        self.footprint_parser = footprint_parser
        self.debug_marker_parser = debug_marker_parser
        self.verify_result = dict(record.verify_result or {})

    def get_plugin_instance(self, plugin_name: str):
        for plugin, run_info in self.run_info_dict.items():
            if plugin.get_plugin_name() == plugin_name:
                return run_info
        return None


class WeeklyCoreAnalyzerReportRebuilder:
    def __init__(
        self,
        service_home_path: str,
        run_record_path: str,
        base_url_root: str = DEFAULT_REPORT_BASE_URL_ROOT,
        reports_root: str | None = None,
        summary_html_path: str | None = None,
        content_urls: list[str] | None = None,
        generate_merged_reports: bool = True,
    ):
        self._service_home_path = service_home_path
        self._run_record_path = os.path.abspath(run_record_path)
        self._env_config = JsonFile(os.path.join(service_home_path, "configs", "env_config.json"))
        self._run_record = JsonFile(self._run_record_path).content
        if "run" not in self._run_record or "tasks" not in self._run_record:
            raise RuntimeError(f"{self._run_record_path} is not a valid run_record.json file")
        self._build_output_dir = Directory(self._run_record["run"]["output_dir"])
        self._job_name = self._run_record["run"]["job_name"]
        self._job_id = self._run_record["run"]["job_id"]
        self._base_url_root = self._normalize_url_root(base_url_root)
        self._reports_root = os.path.abspath(
            reports_root if reports_root else os.path.join(os.path.dirname(self._build_output_dir.absolute_path), "reports")
        )
        self._summary_html_path = os.path.abspath(
            summary_html_path if summary_html_path else os.path.join(self._build_output_dir.absolute_path, "index.html")
        )
        self._selected_content_urls = set(content_urls or [])
        self._generate_merged_reports = generate_merged_reports

        output_home_path = os.path.dirname(os.path.dirname(self._build_output_dir.absolute_path))
        FileManager.instance(FileManager, output_home_path, self._job_name, self._job_id)
        self._plugin_manager = PluginManager.instance(
            PluginManager, self._env_config[ConfigKey.LEPUS_HOME_ENTRY.value]
        )
        self._lepus_home = Directory(self._env_config[ConfigKey.LEPUS_HOME_ENTRY.value])
        self._hugo_bin = self._env_config.content.get(ConfigKey.HUGO_BIN.value)
        self._scaffold_root = self._prepare_scaffold_root()

    def run(self) -> list[PublishedReport]:
        try:
            task_records = self._load_core_analyzer_tasks()
            standalone_reports: dict[tuple[str, int, str], StandaloneReport] = {}
            published_reports: list[PublishedReport] = []

            for record in task_records:
                standalone_report, published_report = self._rebuild_task_report(record)
                published_reports.append(published_report)
                if standalone_report is not None:
                    standalone_reports[(record.content_url, record.target_frame, record.execution_mode)] = standalone_report

            if self._generate_merged_reports:
                self._cleanup_existing_merged_workspaces(task_records)
                published_reports.extend(self._rebuild_merged_reports(standalone_reports))

            self._write_summary_html(published_reports)
            return published_reports
        finally:
            if self._scaffold_root and os.path.isdir(self._scaffold_root.absolute_path):
                shutil.rmtree(self._scaffold_root.absolute_path, ignore_errors=True)

    def _load_core_analyzer_tasks(self) -> list[CoreAnalyzerTaskRecord]:
        task_records: list[CoreAnalyzerTaskRecord] = []
        for task_entry in self._run_record.get("tasks", []):
            plugin_details = task_entry.get("plugin_details", {})
            core_details = plugin_details.get(CoreAnalyzer.__name__)
            if not core_details:
                continue

            content_url = task_entry.get("content_url", "")
            if self._selected_content_urls and content_url not in self._selected_content_urls:
                continue

            target_frames = core_details.get("target_frames") or []
            if not target_frames:
                logger.warning(
                    f"[WARNING] Task {task_entry.get('task_name')} has no CoreAnalyzer target frame, skipping."
                )
                continue

            device_info = task_entry.get("device", {})
            task_records.append(
                CoreAnalyzerTaskRecord(
                    task_name=task_entry.get("task_name", ""),
                    workspace_path=task_entry.get("workspace", ""),
                    execution_mode=task_entry.get("execution_mode", ""),
                    content_url=content_url,
                    trace_type=self._infer_trace_type(content_url, task_entry.get("workspace", "")),
                    target_frame=target_frames[0],
                    status=task_entry.get("status", "failed"),
                    error=task_entry.get("error"),
                    device_name=device_info.get("name", "(N/A)"),
                    gpu_model=device_info.get("gpu_model", "(N/A)"),
                    ddk_version=device_info.get("ddk_version", "(N/A)"),
                    is_static=bool(core_details.get("static", False)),
                    resource_footprint=bool(core_details.get("resource_footprint", False)),
                    command_dependency_chain=bool(core_details.get("command_dependency_chain", False)),
                    plugin_names=list(plugin_details.keys()),
                    verify_result=dict(task_entry.get("verify_result") or {}),
                )
            )

        task_records.sort(key=lambda item: (item.content_url, item.target_frame, item.execution_mode, item.workspace_name))
        return task_records

    def _rebuild_task_report(
        self, record: CoreAnalyzerTaskRecord
    ) -> tuple[StandaloneReport | None, PublishedReport]:
        relative_workspace = self._relative_to_build(record.workspace_path)
        plugins = ", ".join(record.plugin_names)

        if record.status != "success":
            return None, PublishedReport(
                content_url=record.content_url,
                plugins=plugins,
                target_frame=record.target_frame,
                mode=self._mode_label(record.execution_mode),
                report_url=None,
                status="skipped",
                workspace=relative_workspace,
                task_name=record.task_name,
                note=record.error or f"task status is {record.status}",
            )

        if not record.workspace_path or not os.path.isdir(record.workspace_path):
            return None, PublishedReport(
                content_url=record.content_url,
                plugins=plugins,
                target_frame=record.target_frame,
                mode=self._mode_label(record.execution_mode),
                report_url=None,
                status="failed",
                workspace=relative_workspace,
                task_name=record.task_name,
                note=f"workspace not found: {record.workspace_path}",
            )

        try:
            workspace = Directory(record.workspace_path)
            task = self._create_replay_task(record, workspace)
            stage_varing = self._create_stage_varing(task, record.verify_result)
            self._run_stage(StageInitFileBundle(task, exit=False), stage_varing)
            self._normalize_weekly_file_bundle(task.file_bundle)
            self._validate_workspace_bundle(record, task.file_bundle)

            reused_report = self._reuse_existing_report(
                record=record,
                task=task,
                stage_varing=stage_varing,
                plugins=plugins,
                relative_workspace=relative_workspace,
            )
            if reused_report is not None:
                return reused_report

            report_root = workspace.openin(HUGO_DIR_NAME)
            self._reset_report_root(report_root)
            task.report_bundle = FileBundle(report_root, [])
            stage_varing.report_controller = HugoController.static_open(report_root.absolute_path)
            self._run_stage(StageInitReport(task), stage_varing)

            generated_dir = report_root.openin(".generated")
            generated_dir.create()
            generated_bundle = FileBundle(generated_dir, [])
            self._generate_service_entry_like_pages(record, task, stage_varing, generated_bundle)

            report_url = self._build_report_url(record.content_url, record.workspace_name)
            stage_varing.page_url = report_url
            result_packet = ResultPacket(task, stage_varing)
            home_page = DataDrivenHomePageGenerator(HomeDataParser([result_packet])).generate_home_page()
            result_packet.controller.save_page_block(home_page)

            self._build_hugo_site(result_packet.controller, report_url)
            self._publish_report(result_packet.controller.hugo_root, record.content_url, record.workspace_name)

            return (
                StandaloneReport(record=record, result_packet=result_packet, report_url=report_url),
                PublishedReport(
                    content_url=record.content_url,
                    plugins=plugins,
                    target_frame=record.target_frame,
                    mode=self._mode_label(record.execution_mode),
                    report_url=report_url,
                    status="generated",
                    workspace=relative_workspace,
                    task_name=record.task_name,
                    note=f"generated in {report_root.absolute_path}",
                ),
            )
        except Exception as exc:
            logger.error(f"[ERROR] Failed to rebuild report for {record.workspace_path}: {exc}")
            return None, PublishedReport(
                content_url=record.content_url,
                plugins=plugins,
                target_frame=record.target_frame,
                mode=self._mode_label(record.execution_mode),
                report_url=None,
                status="failed",
                workspace=relative_workspace,
                task_name=record.task_name,
                note=str(exc),
            )

    def _reuse_existing_report(
        self,
        record: CoreAnalyzerTaskRecord,
        task: TraceReplayTask,
        stage_varing: StageVaring,
        plugins: str,
        relative_workspace: str,
    ) -> tuple[StandaloneReport | None, PublishedReport] | None:
        report_root = task.workspace.openin(HUGO_DIR_NAME)
        public_index_path = report_root.join("public/index.html")
        if not os.path.isfile(public_index_path):
            return None

        report_url = self._build_report_url(record.content_url, record.workspace_name)
        task.report_bundle = self._build_existing_report_bundle(report_root)
        stage_varing.report_controller = HugoController.static_open(report_root.absolute_path)
        stage_varing.page_url = report_url
        self._run_stage(
            StageInitCoreAnalyzerReportParsers(
                task,
                rp_parser=True,
                footprint_parser=record.resource_footprint,
                debug_marker_parser=True,
            ),
            stage_varing,
        )
        result_packet = ResultPacket(task, stage_varing)
        self._publish_report(result_packet.controller.hugo_root, record.content_url, record.workspace_name)

        return (
            StandaloneReport(record=record, result_packet=result_packet, report_url=report_url),
            PublishedReport(
                content_url=record.content_url,
                plugins=plugins,
                target_frame=record.target_frame,
                mode=self._mode_label(record.execution_mode),
                report_url=report_url,
                status="generated",
                workspace=relative_workspace,
                task_name=record.task_name,
                note=f"reused existing report in {report_root.absolute_path}",
            ),
        )

    def _rebuild_merged_reports(
        self, standalone_reports: dict[tuple[str, int, str], StandaloneReport]
    ) -> list[PublishedReport]:
        published_reports: list[PublishedReport] = []
        pair_keys = sorted({(content_url, target_frame) for content_url, target_frame, _ in standalone_reports.keys()})

        for content_url, target_frame in pair_keys:
            static_report = standalone_reports.get((content_url, target_frame, "static_analyzer"))
            layer_report = standalone_reports.get((content_url, target_frame, "layer"))

            if static_report is None or layer_report is None:
                missing_parts = []
                if static_report is None:
                    missing_parts.append("static")
                if layer_report is None:
                    missing_parts.append("layer")
                published_reports.append(
                    PublishedReport(
                        content_url=content_url,
                        plugins="CoreAnalyzer, ImageSnapshot (merged)",
                        target_frame=target_frame,
                        mode="merged",
                        report_url=None,
                        status="skipped",
                        workspace=self._relative_to_build(static_report.record.content_dir if static_report else layer_report.record.content_dir),
                        task_name=f"merged::{content_url}::{target_frame}",
                        note=f"missing {' and '.join(missing_parts)} report for merge",
                    )
                )
                continue

            try:
                merger = ReportMerger(CORE_ANALYZER_STATIC_LAYER)
                merged_result = merger.merge(static_report.result_packet, layer_report.result_packet)
                home_page = DataDrivenHomePageGenerator(HomeDataParser([merged_result])).generate_home_page()
                merged_result.controller.save_page_block(home_page)

                merged_workspace_name = os.path.basename(merged_result.workspace.absolute_path.rstrip(os.sep))
                report_url = self._build_report_url(content_url, merged_workspace_name)
                self._build_hugo_site(merged_result.controller, report_url)
                self._publish_report(merged_result.controller.hugo_root, content_url, merged_workspace_name)

                published_reports.append(
                    PublishedReport(
                        content_url=content_url,
                        plugins="CoreAnalyzer, ImageSnapshot (merged)",
                        target_frame=target_frame,
                        mode="merged",
                        report_url=report_url,
                        status="generated",
                        workspace=self._relative_to_build(merged_result.workspace.absolute_path),
                        task_name=f"merged::{static_report.record.task_name}+{layer_report.record.task_name}",
                        note=(
                            f"merged from {static_report.record.workspace_name} and "
                            f"{layer_report.record.workspace_name}"
                        ),
                    )
                )
            except Exception as exc:
                logger.error(f"[ERROR] Failed to rebuild merged report for {content_url} frame {target_frame}: {exc}")
                published_reports.append(
                    PublishedReport(
                        content_url=content_url,
                        plugins="CoreAnalyzer, ImageSnapshot (merged)",
                        target_frame=target_frame,
                        mode="merged",
                        report_url=None,
                        status="failed",
                        workspace=self._relative_to_build(static_report.record.content_dir),
                        task_name=f"merged::{static_report.record.task_name}+{layer_report.record.task_name}",
                        note=str(exc),
                    )
                )

        return published_reports

    def _build_workspace_bundle(self, workspace: Directory) -> FileBundle:
        bundle = FileBundle(workspace, [])
        for pattern in [
            CoreAnalyzerFilePattern.RP_GRAPH.value,
            CoreAnalyzerFilePattern.RP_GRAPH_GOLDEN.value,
            CoreAnalyzerFilePattern.CMD_BUF_OBJECTS.value,
            CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value,
            CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT_GOLDEN.value,
            CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value,
            CoreAnalyzerFilePattern.DEPENDENCY_GRAPH.value,
            CoreAnalyzerFilePattern.DEPENDENCY_LOCAL_GRAPH.value,
            CoreAnalyzerFilePattern.SHADER.value,
            CoreAnalyzerFilePattern.SHADER_TAR.value,
            CoreAnalyzerFilePattern.SNAPSHOT.value,
            CoreAnalyzerFilePattern.THUMBNAILS.value,
            CoreAnalyzerFilePattern.LOGS.value,
            CoreAnalyzerFilePattern.CONFIGS.value,
            CoreAnalyzerFilePattern.DEBUG_MARKER.value,
            ImageSnapshotFilePattern.BIN_SNAPSHOT.value,
            ImageSnapshotFilePattern.PPM_SNAPSHOT.value,
        ]:
            bundle.add_files(pattern)
        bundle.bundle[CoreAnalyzerFilePattern.RP_GRAPH.value] = [
            file
            for file in bundle.get_files(CoreAnalyzerFilePattern.RP_GRAPH.value)
            if not file.get_file_name().startswith("golden_")
        ]
        bundle.bundle[CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value] = [
            file
            for file in bundle.get_files(CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value)
            if not file.get_file_name().startswith("golden_")
        ]
        return bundle

    def _create_replay_task(self, record: CoreAnalyzerTaskRecord, workspace: Directory) -> TraceReplayTask:
        plugin_args = self._build_plugin_args(record)
        plugins = []
        run_info_dict = {}

        for plugin_name, plugin_arg_dict in plugin_args.items():
            plugin = self._plugin_manager.get_plugin(plugin_name)
            plugins.append(plugin)
            run_info = plugin.create_run_info(plugin_arg_dict)
            run_info.run_args("").app_env_dict({}).config_jq_expressions({})
            run_info_dict[plugin] = run_info
            run_info_dict.update(plugin.create_dependency_run_info(plugin_args))

        task = TraceReplayTask(
            self._lepus_home,
            self._env_config,
            Platform.X64 if record.is_static else Platform.ANDROID,
            run_info_dict,
            plugins,
            None,
            None,
            self._create_content(record),
            execution_mode=record.execution_mode,
        )
        task.dispatch_device(RecordedDevice(record.device_name, record.gpu_model, record.ddk_version))
        task.dispatch_workspace(workspace)
        return task

    def _build_plugin_args(self, record: CoreAnalyzerTaskRecord) -> dict[str, dict[str, Any]]:
        plugin_args: dict[str, dict[str, Any]] = {}
        if not record.is_static:
            plugin_args[ImageSnapshot.__name__] = {
                "target_frames": [record.target_frame],
            }
        plugin_args[CoreAnalyzer.__name__] = {
            "target_frames": [record.target_frame],
            "static": record.is_static,
            "resource_footprint": record.resource_footprint,
            "command_dependency_chain": record.command_dependency_chain,
        }
        return plugin_args

    def _create_content(self, record: CoreAnalyzerTaskRecord) -> Content:
        return Content(
            self._resolve_trace_path(record),
            record.content_url,
            [record.target_frame],
            {},
            [],
            False,
            {},
            [],
        )

    def _resolve_trace_path(self, record: CoreAnalyzerTaskRecord) -> str:
        suffix = record.trace_type
        for trace_root in self._candidate_trace_roots():
            content_dir = os.path.join(trace_root, record.content_url)
            if not os.path.isdir(content_dir):
                continue
            trace_files = sorted(
                os.path.join(content_dir, entry_name)
                for entry_name in os.listdir(content_dir)
                if entry_name.lower().endswith(f".{suffix}")
            )
            if trace_files:
                return trace_files[0]
        return os.path.join(record.content_dir, f"offline_replay.{suffix}")

    def _create_stage_varing(self, task: TraceReplayTask, verify_result: dict[str, Any]) -> StageVaring:
        stage_varing = StageVaring(task)
        stage_varing.verify_result = dict(verify_result or {})
        return stage_varing

    def _run_stage(self, stage, stage_varing: StageVaring) -> StageVaring:
        stage._stage_varing = stage_varing
        stage.run()
        return stage._stage_varing

    def _generate_service_entry_like_pages(
        self,
        record: CoreAnalyzerTaskRecord,
        task: TraceReplayTask,
        stage_varing: StageVaring,
        generated_bundle: FileBundle,
    ):
        self._run_stage(
            StageGenerateFilesToReport(
                task,
                "SymlinkGenerator",
                {
                    "src_patterns": [
                        CoreAnalyzerFilePattern.RP_GRAPH.value,
                        CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value,
                        CoreAnalyzerFilePattern.LOGS.value,
                        CoreAnalyzerFilePattern.CONFIGS.value,
                    ],
                    "dst_patterns": [
                        CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value,
                        CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value,
                        CoreAnalyzerHugoFilePattern.LOGS_LINK.value,
                        CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value,
                    ],
                },
            ),
            stage_varing,
        )
        self._run_stage(
            StageGenerateFiles(
                task,
                "DependencyGraphGenerator",
                {
                    "dst_bundle": generated_bundle,
                },
            ),
            stage_varing,
        )
        self._run_stage(
            StageGenerateFiles(
                task,
                "ShaderCompressor",
                {
                    "dst_bundle": generated_bundle,
                    "output_bundle": generated_bundle,
                },
            ),
            stage_varing,
        )
        if not record.is_static:
            self._run_stage(
                StageGenerateFiles(
                    task,
                    "PPMConvertor",
                    {
                        "dst_bundle": generated_bundle,
                        "output_bundle": generated_bundle,
                        "thumbnail": True,
                    },
                ),
                stage_varing,
            )
            self._run_stage(
                StageGenerateFiles(
                    task,
                    "PPMConvertor",
                    {
                        "dst_bundle": generated_bundle,
                        "output_bundle": generated_bundle,
                        "thumbnail": False,
                    },
                ),
                stage_varing,
            )
        self._run_stage(
            StageGenerateFilesToReport(
                task,
                "SymlinkGenerator",
                {
                    "src_bundle": generated_bundle,
                    "src_patterns": [
                        CoreAnalyzerFilePattern.SNAPSHOT.value,
                        CoreAnalyzerFilePattern.THUMBNAILS.value,
                        CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value,
                        CoreAnalyzerFilePattern.SHADER_TAR.value,
                    ],
                    "dst_patterns": [
                        CoreAnalyzerHugoFilePattern.SNAPSHOT_LINK.value,
                        CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value,
                        CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value,
                        CoreAnalyzerHugoFilePattern.SHADER_LINK.value,
                    ],
                },
            ),
            stage_varing,
        )
        self._run_stage(
            StageGenerateFilesToReport(
                task,
                "SymlinkGenerator",
                {
                    "src_patterns": [CoreAnalyzerFilePattern.DEBUG_MARKER.value],
                    "dst_patterns": [CoreAnalyzerHugoFilePattern.DEBUG_MARKER_LINK.value],
                },
            ),
            stage_varing,
        )
        self._run_stage(
            StageInitCoreAnalyzerReportParsers(
                task,
                rp_parser=True,
                footprint_parser=record.resource_footprint,
                debug_marker_parser=True,
            ),
            stage_varing,
        )
        if record.resource_footprint:
            self._run_stage(StageGenerateResourceFootprintReport(task), stage_varing)
        self._run_stage(StageGenerateRenderpassReport(task), stage_varing)
        self._run_stage(StageGenerateDebugMarkerReport(task), stage_varing)

    def _validate_workspace_bundle(self, record: CoreAnalyzerTaskRecord, bundle: FileBundle):
        required_patterns = [
            CoreAnalyzerFilePattern.RP_GRAPH.value,
            CoreAnalyzerFilePattern.CONFIGS.value,
            CoreAnalyzerFilePattern.SHADER.value,
        ]
        if record.resource_footprint:
            required_patterns.append(CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value)
        if not record.is_static:
            required_patterns.append(ImageSnapshotFilePattern.PPM_SNAPSHOT.value)

        missing = [pattern.flag for pattern in required_patterns if not bundle.has_files(pattern)]
        if missing:
            raise RuntimeError(
                f"missing required files for {record.workspace_name}: {', '.join(missing)}"
            )

    def _normalize_weekly_file_bundle(self, bundle: FileBundle):
        for pattern in [
            CoreAnalyzerFilePattern.RP_GRAPH.value,
            CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value,
        ]:
            if not bundle.has_files(pattern):
                continue
            bundle.bundle[pattern] = [
                file
                for file in bundle.get_files(pattern)
                if not file.get_file_name().startswith("golden_")
            ]

    def _generate_derived_assets(
        self, record: CoreAnalyzerTaskRecord, raw_bundle: FileBundle, generated_bundle: FileBundle
    ):
        shader_compressor = ShaderCompressor(raw_bundle, [], generated_bundle, output_bundle=generated_bundle)
        shader_compressor.generate()
        shader_compressor.pack()

        dependency_graph_generator = DependencyGraphGenerator(raw_bundle, [], generated_bundle)
        dependency_graph_generator.generate()
        dependency_graph_generator.pack()

        if not record.is_static:
            thumbnail_generator = PPMConvertor(
                raw_bundle,
                [],
                generated_bundle,
                thumbnail=True,
                output_bundle=generated_bundle,
            )
            thumbnail_generator.generate()
            thumbnail_generator.pack()

            snapshot_generator = PPMConvertor(
                raw_bundle,
                [],
                generated_bundle,
                thumbnail=False,
                output_bundle=generated_bundle,
            )
            snapshot_generator.generate()
            snapshot_generator.pack()

    def _symlink_raw_assets(self, raw_bundle: FileBundle, report_bundle: FileBundle):
        generator = SymlinkGenerator(
            src_bundle=raw_bundle,
            dst_patterns=[
                CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value,
                CoreAnalyzerHugoFilePattern.RP_GRAPH_GOLDEN_LINK.value,
                CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value,
                CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_GOLDEN_LINK.value,
                CoreAnalyzerHugoFilePattern.LOGS_LINK.value,
                CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value,
                CoreAnalyzerHugoFilePattern.DEBUG_MARKER_LINK.value,
            ],
            dst_bundle=report_bundle,
            src_patterns=[
                CoreAnalyzerFilePattern.RP_GRAPH.value,
                CoreAnalyzerFilePattern.RP_GRAPH_GOLDEN.value,
                CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT.value,
                CoreAnalyzerFilePattern.RESOURCE_FOOTPRINT_GOLDEN.value,
                CoreAnalyzerFilePattern.LOGS.value,
                CoreAnalyzerFilePattern.CONFIGS.value,
                CoreAnalyzerFilePattern.DEBUG_MARKER.value,
            ],
        )
        generator.generate()
        generator.pack()

    def _symlink_generated_assets(self, generated_bundle: FileBundle, report_bundle: FileBundle):
        generator = SymlinkGenerator(
            src_bundle=generated_bundle,
            dst_patterns=[
                CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value,
                CoreAnalyzerHugoFilePattern.SHADER_LINK.value,
                CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value,
                CoreAnalyzerHugoFilePattern.SNAPSHOT_LINK.value,
            ],
            dst_bundle=report_bundle,
            src_patterns=[
                CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value,
                CoreAnalyzerFilePattern.SHADER_TAR.value,
                CoreAnalyzerFilePattern.THUMBNAILS.value,
                CoreAnalyzerFilePattern.SNAPSHOT.value,
            ],
        )
        generator.generate()
        generator.pack()

    def _build_existing_report_bundle(self, report_root: Directory) -> FileBundle:
        report_bundle = FileBundle(report_root, [])
        for pattern in [
            CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value,
            CoreAnalyzerHugoFilePattern.RP_GRAPH_GOLDEN_LINK.value,
            CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value,
            CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_GOLDEN_LINK.value,
            CoreAnalyzerHugoFilePattern.SHADER_LINK.value,
            CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value,
            CoreAnalyzerHugoFilePattern.SNAPSHOT_LINK.value,
            CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value,
            CoreAnalyzerHugoFilePattern.LOGS_LINK.value,
            CoreAnalyzerHugoFilePattern.CONFIGS_LINK.value,
            CoreAnalyzerHugoFilePattern.DEBUG_MARKER_LINK.value,
            CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value,
        ]:
            report_bundle.add_files(pattern)
        return report_bundle

    def _build_result_packet(
        self,
        record: CoreAnalyzerTaskRecord,
        workspace: Directory,
        raw_bundle: FileBundle,
        report_bundle: FileBundle,
        controller: HugoController,
    ) -> OfflineResultPacket:
        core_analyzer = self._plugin_manager.get_plugin(CoreAnalyzer.__name__)
        run_info_dict = {
            core_analyzer: core_analyzer.create_run_info(
                {
                    "target_frames": [record.target_frame],
                    "static": record.is_static,
                    "resource_footprint": record.resource_footprint,
                    "command_dependency_chain": record.command_dependency_chain,
                }
            )
        }
        if not record.is_static:
            image_snapshot = self._plugin_manager.get_plugin(ImageSnapshot.__name__)
            run_info_dict[image_snapshot] = image_snapshot.create_run_info(
                {"target_frames": [record.target_frame]}
            )

        footprint_parser = None
        footprint_link_files = report_bundle.get_files(CoreAnalyzerHugoFilePattern.RESOURCE_FOOTPRINT_LINK.value)
        if record.resource_footprint and footprint_link_files:
            footprint_parser = ResourceFootprintParser(
                json_file=footprint_link_files[0],
                anchor_func=FootprintPaths.anchor,
            )

        rp_graph_data_parser = RpResultDataParser(raw_bundle, ai=False)
        debug_marker_parser = (
            DebugMarkerParser(raw_bundle)
            if raw_bundle.has_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value)
            else None
        )
        task = RecordedTask(
            task_name=record.task_name,
            execution_mode=record.execution_mode,
            device=RecordedDevice(record.device_name, record.gpu_model, record.ddk_version),
        )
        return OfflineResultPacket(
            record=record,
            task=task,
            workspace=workspace,
            run_info_dict=run_info_dict,
            file_bundle=raw_bundle,
            report_bundle=report_bundle,
            controller=controller,
            rp_graph_data_parser=rp_graph_data_parser,
            footprint_parser=footprint_parser,
            debug_marker_parser=debug_marker_parser,
        )

    def _generate_standalone_pages(self, result_packet: OfflineResultPacket):
        if result_packet.footprint_parser is not None:
            footprint_pages = ResourceFootprintReportGenerator(
                result_packet.footprint_parser,
                result_packet.rp_graph_data_parser,
            ).generate_resource_footprint_pages()
            result_packet.controller.save_pages(footprint_pages)

        renderpass_generator = RenderpassReportGenerator(
            rp_result_data_parser=result_packet.rp_graph_data_parser,
            debug_marker_parser=result_packet.debug_marker_parser,
            footprint_parser=result_packet.footprint_parser,
            hugo_entry=result_packet.workspace.openin(HUGO_DIR_NAME),
            file_bundle=result_packet.report_bundle,
        )
        renderpass_pages = renderpass_generator.generate_renderpass_pages()
        result_packet.controller.save_pages(renderpass_pages)
        renderpass_generator.generate_slice_config_files(result_packet.record.trace_type)
        result_packet.controller.append_custom_css_to_theme(
            renderpass_generator.generate_sidebar_color_css()
        )

        if result_packet.debug_marker_parser is not None:
            debug_marker_page = DebugMarkerReportGenerator(
                result_packet.debug_marker_parser,
                result_packet.rp_graph_data_parser,
            ).generate_debug_marker_page()
            if debug_marker_page is not None:
                result_packet.controller.save_pages([debug_marker_page])

        home_page = DataDrivenHomePageGenerator(HomeDataParser([result_packet])).generate_home_page()
        result_packet.controller.save_page_block(home_page)

    def _build_hugo_site(self, controller: HugoController, report_url: str):
        if not self._hugo_bin:
            raise RuntimeError('"hugo_bin" not found in env_config.json')
        controller.update_base_url(report_url)
        result = HugoBuildHelper.run_hugo_build(self._hugo_bin, controller.hugo_root)
        if result is None or result.returncode != 0:
            raise RuntimeError(f"hugo build failed for {controller.hugo_root}")

    def _publish_report(self, report_root: str, content_url: str, run_name: str):
        self._ensure_report_root_accessible(report_root)
        output_link_path = os.path.join(self._reports_root, content_url, run_name, HUGO_DIR_NAME)
        os.makedirs(os.path.dirname(output_link_path), exist_ok=True)
        HugoBuildHelper.create_symlink(report_root, output_link_path=output_link_path)

    def _ensure_report_root_accessible(self, report_root: str):
        if os.path.isdir(report_root):
            os.chmod(report_root, 0o755)

    def _cleanup_existing_merged_workspaces(self, task_records: list[CoreAnalyzerTaskRecord]):
        content_dirs = {
            record.content_dir
            for record in task_records
            if record.status == "success" and record.workspace_path
        }
        for content_dir in content_dirs:
            for merged_dir in Directory(content_dir).search("run_*_merged_from_*"):
                if os.path.isdir(merged_dir):
                    shutil.rmtree(merged_dir, ignore_errors=True)

    def _prepare_scaffold_root(self) -> Directory:
        scaffold_root = Directory(tempfile.mkdtemp(prefix="lepus-hugo-scaffold-"))
        build_report_root = self._build_output_dir.openin(HUGO_DIR_NAME)

        if self._copy_existing_scaffold(build_report_root, scaffold_root):
            return scaffold_root

        controller = HugoController(scaffold_root.absolute_path)
        if controller.hugo_root != scaffold_root.absolute_path:
            raise RuntimeError(f"unexpected scaffold root {controller.hugo_root}")
        return scaffold_root

    def _copy_existing_scaffold(self, source_root: Directory, scaffold_root: Directory) -> bool:
        if not source_root.exist():
            return False

        required_entries = ["hugo.json", "layouts", "themes"]
        if not all(os.path.exists(source_root.join(relative_path)) for relative_path in required_entries):
            return False

        for relative_path in required_entries:
            self._copy_scaffold_entry(source_root.join(relative_path), scaffold_root.join(relative_path))

        self._copy_scaffold_entry(
            source_root.join("static/js"),
            scaffold_root.join("static/js"),
        )
        return True

    def _copy_scaffold_entry(self, source_path: str, dest_path: str) -> bool:
        if not os.path.exists(source_path):
            return False
        if os.path.isdir(source_path):
            shutil.copytree(source_path, dest_path, dirs_exist_ok=True)
        else:
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            shutil.copy2(source_path, dest_path)
        return True

    def _reset_report_root(self, report_root: Directory):
        self._remove_path(report_root.absolute_path)
        shutil.copytree(self._scaffold_root.absolute_path, report_root.absolute_path)

    def _remove_path(self, target_path: str):
        if os.path.islink(target_path) or os.path.isfile(target_path):
            os.remove(target_path)
        elif os.path.isdir(target_path):
            shutil.rmtree(target_path)

    def _build_report_url(self, content_url: str, run_name: str) -> str:
        return f"{self._base_url_root}{content_url}/{run_name}/"

    def _relative_to_build(self, path: str) -> str:
        try:
            return os.path.relpath(path, self._build_output_dir.absolute_path)
        except ValueError:
            return path

    def _normalize_url_root(self, base_url_root: str) -> str:
        return base_url_root if base_url_root.endswith("/") else base_url_root + "/"

    def _mode_label(self, execution_mode: str) -> str:
        if execution_mode == "static_analyzer":
            return "static"
        if execution_mode == "layer":
            return "layer"
        return execution_mode

    def _infer_trace_type(self, content_url: str, workspace_path: str) -> str:
        for trace_root in self._candidate_trace_roots():
            trace_types = self._search_trace_types(os.path.join(trace_root, content_url))
            if len(trace_types) == 1:
                return next(iter(trace_types))
            if len(trace_types) > 1:
                raise RuntimeError(f"ambiguous trace types for {content_url}: {sorted(trace_types)}")

        workspace_trace_types = self._search_trace_types(workspace_path)
        if len(workspace_trace_types) == 1:
            return next(iter(workspace_trace_types))
        if not workspace_trace_types:
            logger.warning(
                f"[WARNING] Could not infer trace type for {content_url}; defaulting to {FileType.GFXR.value}."
            )
            return FileType.GFXR.value
        raise RuntimeError(f"ambiguous trace types for {content_url}: {sorted(workspace_trace_types)}")

    def _candidate_trace_roots(self) -> list[str]:
        candidate_roots: list[str] = []
        config_trace_root = self._env_config.content.get(ConfigKey.TRACE_FILE_ENTRY.value)
        if config_trace_root:
            candidate_roots.append(config_trace_root)

        normalized_build_output = os.path.normpath(self._build_output_dir.absolute_path)
        path_parts = normalized_build_output.split(os.sep)
        if "outputs" in path_parts:
            outputs_index = path_parts.index("outputs")
            derived_root = os.sep.join(path_parts[:outputs_index] + ["contents"])
            if derived_root:
                candidate_roots.append(derived_root)

        deduped_roots: list[str] = []
        for root in candidate_roots:
            if root and root not in deduped_roots:
                deduped_roots.append(root)
        return deduped_roots

    def _search_trace_types(self, directory_path: str) -> set[str]:
        if not directory_path or not os.path.isdir(directory_path):
            return set()

        trace_types: set[str] = set()
        for entry_name in os.listdir(directory_path):
            lower_name = entry_name.lower()
            if lower_name.endswith(".gfxr"):
                trace_types.add(FileType.GFXR.value)
            elif lower_name.endswith(".vktrace"):
                trace_types.add(FileType.VKTRACE.value)
        return trace_types

    def _write_summary_html(self, published_reports: list[PublishedReport]):
        mode_order = {"static": 0, "layer": 1, "merged": 2}
        ordered_reports = sorted(
            published_reports,
            key=lambda item: (
                item.content_url,
                str(item.target_frame),
                mode_order.get(item.mode, 99),
                item.workspace,
                item.task_name,
            ),
        )

        os.makedirs(os.path.dirname(self._summary_html_path), exist_ok=True)
        with open(self._summary_html_path, "w", encoding="utf-8") as output_file:
            output_file.write(
                """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Batch Reports Index</title>
  <style>
    body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; margin: 24px; }
    table { border-collapse: collapse; width: 100%; }
    th, td { border: 1px solid #ddd; padding: 8px; vertical-align: top; }
    th { background: #f7f7f7; text-align: left; }
    .ok { color: #0a7a0a; font-weight: 600; }
    .skip { color: #a15c00; font-weight: 600; }
    .fail { color: #b00020; font-weight: 600; }
    code { background: #f2f2f2; padding: 1px 4px; border-radius: 4px; }
  </style>
</head>
<body>
  <h1>Batch Reports Index</h1>
"""
            )
            output_file.write(
                f'<p><strong>Base URL Root:</strong> <code>{html.escape(self._base_url_root)}</code></p>\n'
            )
            output_file.write(
                """<table>
    <thead>
        <tr>
            <th>Content Name</th>
            <th>Plugins</th>
            <th>Target Frame</th>
            <th>Mode</th>
            <th>Report URL</th>
            <th>Status</th>
            <th>Workspace</th>
            <th>Task Name</th>
            <th>Note</th>
        </tr>
    </thead>
    <tbody>
"""
            )
            for report in ordered_reports:
                status_class = {
                    "generated": "ok",
                    "skipped": "skip",
                    "failed": "fail",
                }.get(report.status, "skip")
                url_cell = (
                    f'<a href="{html.escape(report.report_url)}">{html.escape(report.report_url)}</a>'
                    if report.report_url
                    else ""
                )
                output_file.write(
                    "<tr>"
                    f"<td>{html.escape(report.content_url)}</td>"
                    f"<td>{html.escape(report.plugins)}</td>"
                    f"<td>{html.escape(str(report.target_frame))}</td>"
                    f"<td>{html.escape(report.mode)}</td>"
                    f"<td>{url_cell}</td>"
                    f'<td><span class="{status_class}">{html.escape(report.status)}</span></td>'
                    f"<td>{html.escape(report.workspace)}</td>"
                    f"<td>{html.escape(report.task_name)}</td>"
                    f"<td>{html.escape(report.note)}</td>"
                    "</tr>\n"
                )
            output_file.write(
                """    </tbody>
</table>
</body>
</html>
"""
            )
