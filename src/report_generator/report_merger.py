from typing import TYPE_CHECKING
import json
import os
import shutil
from file_ops.file import Directory
from file_ops.file_bundle import FileBundle, CompositeFileBundle
from file_ops.file_manager import FileManager
from report_generator.hugo_controller import HugoController
from report_generator.hugo_pattern import HUGO_DIR_NAME
from report_generator.renderpass_generator import RenderpassReportGenerator
from report_generator.renderpass_parser import RpResultDataParser
from plugin.core_analyzer import CoreAnalyzerHugoFilePattern
from util.constants import FileType
from util.device import ResultPacket
from util.basic_utils import logger

if TYPE_CHECKING:
    from util.merge_rules import MergeRules


class ReportMerger:
    """Merges two ResultPackets (static_analyzer + layer) into a single merged
    ResultPacket.

    Strategy
    --------
    1. Copy the complete static Hugo project to a new merged workspace so that
       ``config.toml`` (navigation menu), theme CSS (sidebar colours etc.) and
       all non-renderpass content pages are preserved unchanged.
    2. Overlay the layer run's snapshot/thumbnail image assets on top.
    3. Re-create ``RpResultDataParser`` using a ``CompositeFileBundle`` that
       routes the RP graph and shaders to the static task workspace and the PPM
       snapshots to the layer task workspace.  This gives the parser both the
       structural graph data and the snapshot-to-pass mapping.
    4. Re-run ``RenderpassReportGenerator`` against the merged Hugo project so
       that renderpass pages include snapshot images and thumbnail rows.
    5. Wrap up a merged ``ResultPacket`` whose ``report_bundle`` contains the
       merged Hugo project and whose ``task.device`` reflects the layer device.

    Usage::

        merger = ReportMerger(CORE_ANALYZER_STATIC_LAYER)
        merged_rp = merger.merge(static_rp, layer_rp)
        entry.generate_report([merged_rp])
    """

    def __init__(self, rules: "MergeRules"):
        self._rules = rules

    def merge(self, static_rp: ResultPacket, layer_rp: ResultPacket) -> ResultPacket:
        """Create a merged ResultPacket from static and layer runs.

        Args:
            static_rp: ResultPacket from the static_analyzer task.
            layer_rp:  ResultPacket from the layer task.

        Returns:
            A new ResultPacket suitable for passing to ``generate_report()``.
        """
        file_manager = FileManager.instance(FileManager)

        merged_dir: Directory = file_manager.dispatch_merged_workspace(
            static_rp.workspace, layer_rp.workspace
        )

        hugo_entry: Directory = merged_dir.openin(HUGO_DIR_NAME)

        # 1. Copy the entire static Hugo project to the merged directory.
        #    This preserves config.toml (nav menu), themes/ (custom CSS), all
        #    content pages (footprint, dep graphs, shaders, debug markers) and
        #    the Hugo static/ assets.
        static_hugo_root = static_rp.report_bundle.get_bundle_entry().absolute_path
        if os.path.isdir(static_hugo_root):
            if os.path.exists(hugo_entry.absolute_path):
                shutil.rmtree(hugo_entry.absolute_path)
            shutil.copytree(static_hugo_root, hugo_entry.absolute_path, symlinks=True)
        else:
            hugo_entry.create()

        # 2. Overlay layer snapshot/thumbnail image assets.
        if layer_rp.report_bundle is not None:
            layer_hugo_root = layer_rp.report_bundle.get_bundle_entry().absolute_path
            for asset_dir in ("snapshot", "thumbnails"):
                src = os.path.join(layer_hugo_root, "static", asset_dir)
                dst = os.path.join(hugo_entry.absolute_path, "static", asset_dir)
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst, symlinks=True)

        # 3. Wrap the merged Hugo project without re-initialising it.
        merged_controller = HugoController.static_open(hugo_entry.absolute_path)

        # 4. Build the merged report_bundle:
        #    - Re-scan the merged dir with all patterns from the static report_bundle
        #      (they now exist in the merged dir after copytree).
        #    - Add layer visual patterns (thumbnail/snapshot links) which now also
        #      exist in the merged dir after step 2.
        merged_report_bundle = FileBundle(hugo_entry, [])
        for pattern in static_rp.report_bundle.bundle.keys():
            merged_report_bundle.add_files(pattern)
        merged_report_bundle.add_files(CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value)
        merged_report_bundle.add_files(CoreAnalyzerHugoFilePattern.SNAPSHOT_LINK.value)

        # 5. Create a composite task-level bundle for RpResultDataParser.
        #    Routes RP_GRAPH/shaders to static workspace, PPM snapshots to layer.
        composite_task_bundle = CompositeFileBundle(
            bundles={
                "static_analyzer": static_rp.file_bundle,
                "layer": layer_rp.file_bundle,
            },
            rules=self._rules,
            merged_dir=merged_dir,
        )

        # 6. Re-create RpResultDataParser with both structural data and snapshots.
        new_rp_parser = RpResultDataParser(
            file_bundle=composite_task_bundle,
            ai=getattr(static_rp.task, "ai", False),
        )

        # 7. Build the snapshot source attribution note.
        snapshot_source_info = self._build_snapshot_source_info(layer_rp)

        # 8. Re-run renderpass report generation against the merged Hugo project.
        renderpass_gen = RenderpassReportGenerator(
            rp_result_data_parser=new_rp_parser,
            debug_marker_parser=static_rp.debug_marker_parser,
            footprint_parser=static_rp.footprint_parser,
            hugo_entry=hugo_entry,
            file_bundle=merged_report_bundle,
            snapshot_source_info=snapshot_source_info,
        )
        pass_pages = renderpass_gen.generate_renderpass_pages()
        merged_controller.save_pages(pass_pages)

        # 9. Generate slice config JSON files.
        #    For gfxr merged mode, the primary parser's cmd_buf IDs come from
        #    the x64 static analysis and are wrong for Android replay. We build
        #    a separate layer-only parser and bridge via api_ordered_pass_id.
        #    For vktrace (or other types), the primary parser's IDs are correct.
        content_type = static_rp.content.type.value
        if content_type == FileType.GFXR.value:
            layer_rp_parser = RpResultDataParser(
                file_bundle=layer_rp.file_bundle,
                ai=getattr(static_rp.task, "ai", False),
            )
            self._generate_gfxr_merged_slice_configs(
                new_rp_parser, layer_rp_parser, hugo_entry
            )
        else:
            renderpass_gen.generate_slice_config_files(content_type)

        sidebar_color_css = renderpass_gen.generate_sidebar_color_css()
        merged_controller.append_custom_css_to_theme(sidebar_color_css)

        # 10. Assemble the merged ResultPacket.
        merged_rp = ResultPacket.create_merged(
            static_rp=static_rp,
            layer_rp=layer_rp,
            merged_dir=merged_dir,
            merged_controller=merged_controller,
        )
        merged_rp.report_bundle = merged_report_bundle
        merged_rp.rp_graph_data_parser = new_rp_parser

        return merged_rp

    @staticmethod
    def _generate_gfxr_merged_slice_configs(
        static_parser: RpResultDataParser,
        layer_parser: RpResultDataParser,
        hugo_entry: Directory,
    ):
        """Generate slice config JSONs for gfxr merged mode.

        In gfxr merged mode the ``cmd_buf_begin_id`` / ``cmd_buf_pass_id`` values
        required for Android replay must come from the layer RP graph, while the
        file names use the static ``node.index`` so that page links resolve.

        The two RP graphs are bridged via ``api_ordered_pass_id`` which is derived
        from API call order and is therefore identical in both analyses.

        Args:
            static_parser: RpResultDataParser built from static (or composite) bundle.
            layer_parser:  RpResultDataParser built from the layer-only bundle.
            hugo_entry:    Hugo project root directory.
        """
        slice_config_dir = hugo_entry.join("static/slice_config")

        # Purge the entire slice_config directory copied from the static Hugo
        # project — static cmd_buf IDs are wrong for Android replay and must
        # not persist.  We own all frames, so a full rmtree is correct.
        if os.path.isdir(slice_config_dir):
            shutil.rmtree(slice_config_dir)
        os.makedirs(slice_config_dir)

        # Regenerate: static node.index in filename, layer cmd_buf IDs in content.
        for frame_id in static_parser.target_frames:
            for node in static_parser.get_nodes(frame_id):
                if not RenderpassReportGenerator._is_sliceable_node(node):
                    continue
                if node.api_ordered_pass_id is None:
                    continue
                layer_node_idx = layer_parser.get_node_id_by_api_ordered_pass_id(
                    frame_id, node.api_ordered_pass_id
                )
                if layer_node_idx is None:
                    continue
                layer_node = layer_parser.get_node(frame_id, layer_node_idx)
                if layer_node is None or not RenderpassReportGenerator._is_sliceable_node(layer_node):
                    continue
                config_json = RenderpassReportGenerator._build_slice_config_json(
                    "gfxr", frame_id, layer_node
                )
                output_path = os.path.join(
                    slice_config_dir,
                    f"frame_{frame_id}_pass_{node.index}_slice_config.json"
                )
                with open(output_path, "w", encoding="utf-8") as f:
                    json.dump(config_json, f, separators=(',', ':'))

    @staticmethod
    def _build_snapshot_source_info(layer_rp: ResultPacket) -> str:
        """Build the snapshot source attribution string from the layer device."""
        try:
            device = layer_rp.task.device
            name = device.get_device_name() or "unknown"
            gpu = device.get_gpu_model() or "unknown GPU"
            ddk = device.get_ddk_version() or "unknown DDK"
            return f"Snapshots provided by: {name} ({gpu}, DDK: {ddk})"
        except Exception as exc:
            logger.warning(f"[WARNING] ReportMerger: could not read layer device info: {exc}")
            return "Snapshots provided by: layer device (info unavailable)"
