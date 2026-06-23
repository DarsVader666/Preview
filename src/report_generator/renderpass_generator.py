"""
Renderpass page and table generator for Hugo site.

Generates markdown pages and tables from renderpass analysis results.
"""
import json
import os
import re
from report_generator.blocks import *
from report_generator.debug_marker_parser import DebugMarkerParser
from report_generator.renderpass_parser import *
from pathlib import Path
from report_generator.hugo_pattern import *
from report_generator.footprint_parser import ResourceFootprintParser
from typing import Any, Dict, List, Optional

# Maps shader file extension to Pascal-case tab display name.
# Declaration order = Vulkan pipeline execution order = tab display order.
# Graphics (mesh): Task → Mesh → Fragment
# Graphics (traditional): Vertex → Tess Control → Tess Eval → Geometry → Fragment
# Compute: Compute
# Ray tracing: Ray Gen → Intersection → Any Hit → Closest Hit → Miss → Callable
SHADER_STAGE_EXT_TO_DISPLAY: Dict[str, str] = {
    ".task": "Task",
    ".mesh": "Mesh",
    ".vert": "Vertex",
    ".tesc": "Tess Control",
    ".tese": "Tess Eval",
    ".geom": "Geometry",
    ".frag": "Fragment",
    ".comp": "Compute",
    ".rgen": "Ray Gen",
    ".rint": "Intersection",
    ".rahit": "Any Hit",
    ".rchit": "Closest Hit",
    ".rmiss": "Miss",
    ".rcall": "Callable",
}

# Maps VkShaderStage flag string to file extension.
SHADER_STAGE_FLAG_TO_EXT: Dict[str, str] = {
    "VK_SHADER_STAGE_VERTEX_BIT": ".vert",
    "VK_SHADER_STAGE_TESSELLATION_CONTROL_BIT": ".tesc",
    "VK_SHADER_STAGE_TESSELLATION_EVALUATION_BIT": ".tese",
    "VK_SHADER_STAGE_GEOMETRY_BIT": ".geom",
    "VK_SHADER_STAGE_FRAGMENT_BIT": ".frag",
    "VK_SHADER_STAGE_COMPUTE_BIT": ".comp",
    "VK_SHADER_STAGE_RAYGEN_BIT_KHR": ".rgen",
    "VK_SHADER_STAGE_ANY_HIT_BIT_KHR": ".rahit",
    "VK_SHADER_STAGE_CLOSEST_HIT_BIT_KHR": ".rchit",
    "VK_SHADER_STAGE_MISS_BIT_KHR": ".rmiss",
    "VK_SHADER_STAGE_INTERSECTION_BIT_KHR": ".rint",
    "VK_SHADER_STAGE_CALLABLE_BIT_KHR": ".rcall",
    "VK_SHADER_STAGE_TASK_BIT_EXT": ".task",
    "VK_SHADER_STAGE_MESH_BIT_EXT": ".mesh",
}


def _shader_code_language(ext: str) -> str:
    if ext == ".spvasm":
        return "asm"
    return "glsl"


def _display_pass_name(pass_name: str, node: Node) -> str:
    if pass_name.startswith("DataGraph") and getattr(node, 'extra_info', None) \
            and getattr(node.extra_info, 'data_graph_pass', None) \
            and getattr(node.extra_info.data_graph_pass, 'optical_flow', None):
        return pass_name.replace("DataGraph", "DataGraph | OpticalFlow", 1)
    return pass_name


class RenderpassReportGenerator:
    """
    Generates detailed renderpass report pages for Hugo site from parsed analysis data.

    Attributes:
        rp_result_data_parser (RpResultDataParser): Parser for renderpass results.
        table_generator (RenderpassTableGenerator): Table generator for overview pages.
        file_bundle (FileBundle): Bundle of files for the report.

    Methods:
        generate_renderpass_pages(): Generate all renderpass pages for target frames.
        _generate_renderpass_page(): Generate a single renderpass page for a node.
        ... (other tab/page generation helpers)
    """
    def __init__(self, rp_result_data_parser: RpResultDataParser, debug_marker_parser: DebugMarkerParser, footprint_parser: ResourceFootprintParser, hugo_entry: Directory, file_bundle: FileBundle, snapshot_source_info: Optional[str] = None):
        """
        Initializes RenderpassReportGenerator.

        Args:
            rp_result_data_parser (RpResultDataParser): Parser for renderpass results.
            debug_marker_parser (DebugMarkerParser): Parser for debug markers.
            footprint_parser (ResourceFootprintParser): Parser for resource footprint data.
            hugo_entry (Directory): Entry to hugo.
            file_bundle (FileBundle): Bundle of files for the report.
            snapshot_source_info (str, optional): Note shown at the top of each frame
                table identifying the snapshot source device/GPU/DDK. When None, no
                note is rendered (default static/layer single-mode behaviour).
        Returns:
            None
        """
        self.rp_result_data_parser = rp_result_data_parser
        self.debug_marker_parser = debug_marker_parser
        self.footprint_parser = footprint_parser
        self.hugo_entry = hugo_entry
        self.file_bundle = file_bundle
        self.table_generator = RenderpassTableGenerator(rp_result_data_parser, debug_marker_parser, hugo_entry, footprint_parser, snapshot_source_info)
        self.overview_generator = RenderPassOverViewGenerator(rp_result_data_parser, file_bundle)

    @staticmethod
    def _is_sliceable_node(node: Node) -> bool:
        flags = getattr(node, "flags", "") or ""
        return (
            "host_sync" not in flags
            and "host_write" not in flags
            and "barrier" not in flags
        )

    @staticmethod
    def _slice_config_relpath(frame_id: int, node_index: int) -> str:
        return f"slice_config/frame_{frame_id}_pass_{node_index}_slice_config.json"

    @classmethod
    def _slice_config_url(cls, frame_id: int, node_index: int) -> str:
        return f"/{cls._slice_config_relpath(frame_id, node_index)}"

    @staticmethod
    def _build_slice_config_json(trace_type: str, frame_id: int, node: Node) -> Dict[str, Any]:
        if trace_type == "vktrace":
            return {
                "trace_type": "vktrace",
                "target_frames": [frame_id],
                "begin_gid": node.begin_gid,
                "end_gid": node.end_gid,
                "slice_pass_count": 1,
            }
        return {
            "trace_type": "gfxr",
            "target_frames": [frame_id],
            "slice_cmd_buf_begin_id": node.cmd_buf_begin_id,
            "slice_pass_start_id": node.cmd_buf_pass_id,
            "slice_pass_count": 1,
        }

    def generate_slice_config_files(self, content_type: str):
        """Generate slice config JSON files for each sliceable node.

        Writes one JSON file per sliceable pass into ``hugo_entry/static/slice_config/``.
        The JSON content uses IDs from the primary ``rp_result_data_parser``, which
        is correct for static-only, layer-only, and vktrace merged modes.

        For gfxr merged mode, the primary parser's cmd_buf IDs come from x64 static
        analysis and are incorrect for Android replay.  That case is handled by
        ``ReportMerger`` directly — this method is not called for gfxr merged.

        Args:
            content_type: Trace type string (``"gfxr"`` or ``"vktrace"``).
        """
        slice_config_dir = self.hugo_entry.join("static/slice_config")
        os.makedirs(slice_config_dir, exist_ok=True)

        for frame_id in self.rp_result_data_parser.target_frames:
            for node in self.rp_result_data_parser.get_nodes(frame_id):
                if not self._is_sliceable_node(node):
                    continue
                config_json = self._build_slice_config_json(content_type, frame_id, node)
                output_path = os.path.join(
                    slice_config_dir,
                    f"frame_{frame_id}_pass_{node.index}_slice_config.json"
                )
                with open(output_path, "w", encoding="utf-8") as f:
                    json.dump(config_json, f, separators=(',', ':'))

    def _uid_to_block(self, uid: Any, link_text: Optional[str] = None) -> Block:
        """Render an id/uid/handle as a LinkBlock when possible.

        Defensive against:
        - uid being non-string (int/bytes/etc)
        - uid being None
        - footprint parser throwing
        """
        if uid is None:
            return TextBlock(link_text or "None")

        uid_str = str(uid)
        text = link_text or uid_str

        if self.footprint_parser:
            try:
                url = self.footprint_parser.get_link(uid_str)
            except Exception:
                url = None
            if url:
                return LinkBlock(url=url, text=text, inline=True)

        return TextBlock(text)

    def _collect_resource_info_block(self, resources: dict) -> Block:
        """Render resource uid list as text or links.

        If self.footprint_parser is available and can provide a link for a uid,
        render that uid as a LinkBlock (text remains the uid). Otherwise, fall
        back to plain text.
        """
        resources = resources or {}

        img_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "image"]
        buf_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "buffer"]
        as_buf_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "as"]
        tensor_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "tensor"]

        blocks: List[Block] = []
        if img_res_uids:
            blocks.append(TextBlock("image:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in img_res_uids])
        if buf_res_uids:
            blocks.append(TextBlock("buffer:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in buf_res_uids])
        if as_buf_res_uids:
            blocks.append(TextBlock("as:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in as_buf_res_uids])
        if tensor_res_uids:
            blocks.append(TextBlock("tensor:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in tensor_res_uids])

        return CompositeBlock(blocks, delimiter="\n") if blocks else TextBlock("None")

    def generate_renderpass_pages(self) -> List[PageBlock]:
        """
        Generates all renderpass pages for each target frame.

        Returns:
            List[PageBlock]: List of page blocks.
        """
        pass_pages = []

        # Generate overview page
        pass_pages.append(self.overview_generator.generate_renderpass_overview())

        for frame_id in self.rp_result_data_parser.target_frames:
            # Get all nodes for the current frame
            nodes = self.rp_result_data_parser.get_nodes(frame_id)
            submissions = self.rp_result_data_parser.get_submissions(frame_id)
            pass_pages.append(self.table_generator.generate_page_with_table(frame_id, nodes, submissions))

            for node in nodes:
                pass_page_block = self._generate_renderpass_page(frame_id, node)
                pass_pages.append(pass_page_block)
        
        return pass_pages
    
    def generate_sidebar_color_css(self) -> str:
        """Pass colors are now emitted as an inline border on each sidebar item
        (via the ``sidebar_color`` page param), so no global color stylesheet is
        generated. A per-pass ``a[href*=...]`` selector list made style recalc
        O(selectors x links), costing seconds per navigation on large reports.
        Kept as a no-op so existing call sites stay valid."""
        return ""

    def _attachment_desc_block(self, hdl: str, desc, resolution: str) -> 'CompositeBlock':
        """Build a CompositeBlock for a single attachment descriptor row.

        Args:
            hdl (str): Image handle UID string.
            desc (ImageRenderInfo): Attachment render info.
            resolution (str): Resolution string for display.

        Returns:
            CompositeBlock: Formatted attachment description block.
        """
        lines = []
        lines += [
            CompositeBlock([TextBlock("image handle: "), self._uid_to_block(hdl)], delimiter=""),
            TextBlock(f"mip: {desc.mip}"),
            TextBlock(f"layer: {desc.layer}"),
            TextBlock(f"resolution: {resolution}"),
            TextBlock(f"format: {desc.format}"),
            TextBlock(f"load op: {desc.load_op}"),
            TextBlock(f"store op: {desc.store_op}"),
            TextBlock(f"stencil load op: {desc.stencil_load_op}"),
            TextBlock(f"stencil store op: {desc.stencil_store_op}"),
        ]
        if desc.clear_value is not None:
            lines.append(TextBlock(f"clear value: {desc.clear_value}"))
        
        lines.append(TextBlock("\n"))
        return CompositeBlock(lines, delimiter="\n")

    def _generate_output_info_tab(self, img_blocks: list, desc_blocks: list):
        """
        Generates the Output Info tab for images and descriptions.

        Args:
            img_blocks (list): List of image blocks.
            desc_blocks (list): List of description blocks.

        Returns:
            TabBlock: Output info tab block.
        """
        headers = ["Image", "FBO / Dispatch Description"]

        if not img_blocks and not desc_blocks:
            return TabBlock(tab_title="Output Info", content=TableBlock(headers=headers, rows=[("None", "None")]))

        if not img_blocks:
            data = list(zip([None] * len(desc_blocks), desc_blocks))
        elif not desc_blocks:
            data = list(zip(img_blocks, [None] * len(img_blocks)))
        else:
            data = list(zip(img_blocks, desc_blocks))
        
        output_info_tab_block = TabBlock(
            tab_title="Output Info",
            content=TableBlock(headers=headers, rows=data)
        )

        return output_info_tab_block

    def _generate_graphics_output_info_tab(self, frame_idx: int, node_data: Node):
        """
        Generates Output Info tab for graphics passes.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabBlock: Output info tab block.
        """
        img_blocks, desc_blocks = [], []

        extra_info = node_data.extra_info
        img_render_infos = extra_info.graphics_pass.output_info.render_target_infos

        for hdl, descs in img_render_infos.items():
            for i, desc in enumerate(descs):
                match_files = self.rp_result_data_parser.get_snapshots(frame_idx, node_data.index, (hdl, i))
                blocks = []
                for file in match_files:
                    block = ImageBlock(CoreAnalyzerFilePattern.SNAPSHOT.value.fill(["/", os.path.splitext(os.path.basename(file))[0]]))
                    blocks.append(block)

                img_blocks.append(CompositeBlock(blocks) if blocks else None)

                desc_blocks.append(self._attachment_desc_block(hdl, desc, extra_info.graphics_pass.output_info.resolution))

        return self._generate_output_info_tab(img_blocks, desc_blocks)

    def _collect_resource_info(self, resources: dict):
        """
        Collects and formats resource info for a node.

        Args:
            resources (dict): Resource dictionary.

        Returns:
            str: Formatted resource info string.
        """
        img_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "image"]
        buf_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "buffer"]
        as_buf_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "as"]
        text = ""
        if img_res_hdls:
            text += "image: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in img_res_hdls) + "\n"
        if buf_res_hdls:
            text += "buffer: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in buf_res_hdls) + "\n"
        if as_buf_res_hdls:
            text += "as: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in as_buf_res_hdls) + "\n"
        return text

    def _format_host_sync_info_for_table(self, host_sync_info) -> Block:
        if not host_sync_info:
            return TextBlock("None")

        blocks: List[Block] = [
            TextBlock(f"scope: {getattr(host_sync_info, 'scope', None)}"),
            TextBlock(f"queue: {getattr(host_sync_info, 'queue', None)}"),
        ]
        fences = getattr(host_sync_info, 'fences', None) or []
        blocks.append(TextBlock("fences:", bold=True) + TextBlock("\n".join([str(f) for f in fences]) if fences else " None"))
        return CompositeBlock(blocks, delimiter="\n")

    def _generate_basic_description_data(self, frame_idx: int, node_data: Node, include_resources: bool = True):
        """
        Generates basic description table data for a node.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            Tuple[List[str], List]: Table headers and data rows.
        """
        pass_name = self.rp_result_data_parser.get_pass_name(frame_idx, node_data.index)
        begin_gid = node_data.begin_gid
        end_gid = node_data.end_gid

        headers: List[str] = ["Pass Name"]
        row: List[Any] = [pass_name]

        if begin_gid == end_gid:
            headers.append("GID")
            row.append(begin_gid)
        else:
            headers.extend(["Begin GID", "End GID"])
            row.extend([begin_gid, end_gid])

        submission_index = getattr(node_data, 'submission', None)
        if submission_index is not None:
            headers.append("Submission Index")
            row.append(
                LinkBlock(
                    url=f"/renderpass/frame_{frame_idx}/#submission-idx-{submission_index}",
                    text=str(submission_index),
                    inline=True,
                )
            )

        host_sync = getattr(node_data, 'host_sync_info', None)
        if host_sync is not None:
            headers.append("Sync Info")
            row.append(self._format_host_sync_info_for_table(host_sync))

        if include_resources:
            headers.append("Resources")
            resources = ExpandBlock(title="Resources", content=EmptyBlock(), expanded=False)
            resources.content = CompositeBlock([
                TextBlock("Input resources:", bold=True, paragraph=True),
                self._collect_resource_info_block(node_data.input_resource),
                TextBlock("Output resources:", bold=True, paragraph=True),
                self._collect_resource_info_block(node_data.output_resource),
            ])
            row.append(resources)

        if self._is_sliceable_node(node_data):
            headers.append("Slice Config")
            row.append(
                LinkBlock(
                    url=self._slice_config_url(frame_idx, node_data.index),
                    text="Slice Config JSON",
                    inline=True,
                )
            )

        return headers, [row]

    def _generate_graphics_basic_description_tab(self, frame_idx: int, node_data: Node):
        """
        Generates Basic Description tab for graphics passes.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabBlock: Basic description tab block.
        """
        header, data = self._generate_basic_description_data(frame_idx, node_data)

        insert_at = header.index("Resources") if "Resources" in header else len(header)

        header.insert(insert_at, "Pipeline Count")
        data[0].insert(insert_at, len(node_data.pipelines))

        header.insert(insert_at + 1, "Resolution")
        data[0].insert(insert_at + 1, node_data.extra_info.graphics_pass.output_info.resolution)

        header.insert(insert_at + 2, "Draw Count")
        data[0].insert(insert_at + 2, node_data.extra_info.graphics_pass.output_info.draw_call_count)
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_rtp_basic_description_tab(self, frame_idx: int, node_data: Node) -> TabBlock:
        """Generate Basic Description tab for ray tracing pipeline passes."""
        header, data = self._generate_basic_description_data(frame_idx, node_data)
        insert_at = header.index("Resources") if "Resources" in header else len(header)
        header.insert(insert_at, "Pipeline Count")
        data[0].insert(insert_at, len(node_data.pipelines))
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_dependency_info_tab(self, curr_frame: int, node_data: Node):
        """
        Generates Dependency Info tab for a node.

        Args:
            curr_frame (int): Current frame index.
            node_data (Node): Node data.

        Returns:
            TabBlock: Dependency info tab block.
        """
        unique_pre_indices, unique_suc_indices = self.rp_result_data_parser.get_solid_neighbors(
            curr_frame, node_data.index, include_cross_frame=True
        )

        def make_node_block(frame_index, node_index):
            node_text = f"Pass {self.rp_result_data_parser.get_node_padding_index(frame_index, node_index)}"
            if self.debug_marker_parser and self.debug_marker_parser.has_debug_marker_data():
                rp_object_name = self.debug_marker_parser.get_marker_object_name_by_uid(node_data.renderpass)
                if rp_object_name:
                    node_text += f" ({rp_object_name})"
            if curr_frame != frame_index:
                node_text += f" (F{frame_index})"
            if frame_index in self.rp_result_data_parser.target_frames:
                return LinkBlock(url=f"/renderpass/frame_{frame_index}/pass_{self.rp_result_data_parser.get_node_padding_index(frame_index, node_index)}", text=node_text)
            else:
                return TextBlock(node_text, paragraph=True)

        depends_on_blocks = CompositeBlock([make_node_block(frame_index, node_index) for (frame_index, node_index) in unique_pre_indices])
        depended_by_blocks = CompositeBlock([make_node_block(frame_index, node_index) for (frame_index, node_index) in unique_suc_indices])

        header = ["Depends On", "Depended By"]
        data = [
            [
                depends_on_blocks if depends_on_blocks.blocks else "None",
                depended_by_blocks if depended_by_blocks.blocks else "None"
            ]
        ]

        local_graph = EmptyBlock()
        if depended_by_blocks.blocks or depends_on_blocks.blocks:
            image_name = CoreAnalyzerFilePattern.DEPENDENCY_LOCAL_GRAPH.value.fill(["", curr_frame, node_data.index, ".svg"])
            static_root_path = self.hugo_entry.join(HugoFilePattern.STATIC_FILES.value.flag)
            local_graph = ImageBlock(
                src=f"/{os.path.relpath(CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value.fill([f'{self.hugo_entry.absolute_path}/', image_name]), static_root_path)}"
            )
        tabs_page_block = TabBlock(content=TableBlock(headers=header, rows=data)+local_graph, tab_title="Dependency Info")
        return tabs_page_block
    
    def _generate_issue_info_tab(self, frame_idx: int, node_data: Node):
        """
        Generates Issue Info tab for a node with links to pass pages and footprint pages.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabBlock: Issue info tab block.
        """
        head = ["Issue Type", "Description"]
        issue_detector = self.rp_result_data_parser.issue_detector_parser
        node_issues = issue_detector.get_node_issue(frame_idx, node_data)
        if not node_issues:
            rows = [["None", "None"]]
            return TabBlock(tab_title="Issues", content=TableBlock(headers=head, rows=rows))

        rows = []
        for issue_type, issue_desc in node_issues.items():
            if issue_type == "warning_storage_images":
                desc_block = self._build_warning_storage_issue_block(node_data)
            elif issue_type == "barrier_validation":
                desc_block = self._build_barrier_issue_block(frame_idx, node_data)
            else:
                desc_block = TextBlock(issue_desc, paragraph=True)
            rows.append([issue_type, desc_block])

        return TabBlock(tab_title="Issues", content=TableBlock(headers=head, rows=rows))

    def _build_warning_storage_issue_block(self, node_data: Node) -> Block:
        """Build a block for warning storage image issues with links."""
        issue_detector = self.rp_result_data_parser.issue_detector_parser
        uids = issue_detector.get_node_warning_image_uids(node_data)
        if not uids:
            return TextBlock(issue_detector.check_warning_storage_imgs(node_data.index), paragraph=True)

        blocks = [TextBlock("Images created with VK_IMAGE_USAGE_STORAGE_BIT flag but not stored in shader:", paragraph=True)]
        for uid in uids:
            img_block = TextBlock(uid)
            if self.footprint_parser:
                link = self.footprint_parser.get_image_link(uid)
                if link:
                    img_block = LinkBlock(url=link, text=uid, inline=True)
            blocks.append(img_block)
        return CompositeBlock(blocks)

    def _build_barrier_issue_block(self, frame_idx: int, node_data: Node) -> Block:
        """Build a block for barrier validation issues with links to pass pages and resources."""
        issue_detector = self.rp_result_data_parser.issue_detector_parser
        structured = issue_detector.get_node_barrier_issues_structured(frame_idx, node_data.index)
        if not structured:
            text = issue_detector.get_node_validation_issue(frame_idx, node_data.index)
            return TextBlock(text, paragraph=True)

        blocks = []
        for entry in structured:
            src_cell = TextBlock(f"F{entry['src_frame']}:Pass{entry['src_node']}")
            dst_cell = TextBlock(f"F{entry['dst_frame']}:Pass{entry['dst_node']}")
            if entry["src_frame"] in self.rp_result_data_parser.target_frames:
                pad_idx = self.rp_result_data_parser.get_node_padding_index(entry["src_frame"], entry["src_node"])
                src_cell = LinkBlock(
                    url=f"/renderpass/frame_{entry['src_frame']}/pass_{pad_idx}/",
                    text=f"F{entry['src_frame']}:Pass{entry['src_node']}",
                    inline=True
                )
            if entry["dst_frame"] in self.rp_result_data_parser.target_frames:
                pad_idx = self.rp_result_data_parser.get_node_padding_index(entry["dst_frame"], entry["dst_node"])
                dst_cell = LinkBlock(
                    url=f"/renderpass/frame_{entry['dst_frame']}/pass_{pad_idx}/",
                    text=f"F{entry['dst_frame']}:Pass{entry['dst_node']}",
                    inline=True
                )

            resource_cell = TextBlock(entry["resource"])
            if self.footprint_parser:
                res_link = (self.footprint_parser.get_image_link(entry["resource"])
                            or self.footprint_parser.get_buffer_link(entry["resource"])
                            or self.footprint_parser.get_as_link(entry["resource"]))
                if res_link:
                    resource_cell = LinkBlock(url=res_link, text=entry["resource"], inline=True)

            blocks.append(CompositeBlock([
                src_cell, TextBlock(" → "), dst_cell,
                TextBlock(" ("), resource_cell, TextBlock(f"): {entry['reason']}")
            ], delimiter=""))
        return CompositeBlock(blocks)

    def _generate_graphics_pass_info_tabs(self, frame_idx: int, node_data: Node):
        """
        Generates all info tabs for a graphics pass node.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabsBlock: Tabs block containing all info tabs.
        """
        output_info_tab = self._generate_graphics_output_info_tab(frame_idx, node_data)
        basic_description_tab = self._generate_graphics_basic_description_tab(frame_idx, node_data)
        dependency_info_tab = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock(
            tabs=[
                output_info_tab,
                basic_description_tab,
                dependency_info_tab,
                issue_info_tab
            ],
        )

    def _generate_compute_and_rtp_output_info_tab(self, frame_idx: int, node_data: Node, pass_type: str):
        """
        Generates Output Info tab for compute or ray tracing passes.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.
            pass_type (str): Pass type ('compute_pass' or 'raytracing_pass').

        Returns:
            TabBlock: Output info tab block.
        """
        regex = re.compile(COMPUTE_RTP_PATTERN_TEMPLATE.format(
            frame=frame_idx,
            pid=node_data.api_ordered_pass_id,
            ptype=pass_type
        ))

        info = defaultdict(lambda: {
            "format": None,
            "resolution": None,
            "mips": set(),
            "layers": set(),
            "files": []
        })

        snapshot_files = self.rp_result_data_parser.get_snapshots(frame_idx, node_data.index)
        for snapshot_file in snapshot_files:
            basename = os.path.basename(snapshot_file)
            match = regex.match(basename)
            if not match:
                continue
            idx, fmt, mip, layer, res = match.groups()
            rec = info[idx]

            if rec["format"] is None:
                rec["format"] = fmt
                rec["resolution"] = res
            rec["mips"].add(mip)
            rec["layers"].add(layer)
            rec["files"].append(basename)

        desc_blocks = []
        img_blocks = []
        for idx in sorted(info.keys(), key=lambda x: int(x)):
            rec = info[idx]
            # Description text
            text = (
                f"format: {rec['format']}\n"
                f"resolution: {rec['resolution']}\n"
                f"mip count: {len(rec['mips'])}\n"
                f"layer count: {len(rec['layers'])}"
            )
            desc_blocks.append(TextBlock(text, paragraph=True))

            # Composite image block
            composite = None
            for file in rec['files']:
                block = ImageBlock(CoreAnalyzerFilePattern.SNAPSHOT.value.fill(["/", os.path.splitext(os.path.basename(file))[0]]))
                composite = block if composite is None else composite + block
            img_blocks.append(composite)

        return self._generate_output_info_tab(img_blocks, desc_blocks)

    def _generate_compute_basic_description_tab(self, frame_idx: int, node_data: Node):
        """
        Generates Basic Description tab for compute passes.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabBlock: Basic description tab block.
        """
        header, data = self._generate_basic_description_data(frame_idx, node_data)

        insert_at = header.index("Resources") if "Resources" in header else len(header)
        header.insert(insert_at, "Pipeline Count")
        data[0].insert(insert_at, len(node_data.pipelines))

        header.insert(insert_at + 1, "Group Size")
        header.insert(insert_at + 2, "Local Size")
        compute_info = node_data.extra_info.compute_pass
        if compute_info.is_indirect:
            group_size = "unknown"
        else:
            group_size = f"({compute_info.group_x}, {compute_info.group_y}, {compute_info.group_z})"
        local_size = f"({compute_info.local_x}, {compute_info.local_y}, {compute_info.local_z})"
        data[0].insert(insert_at + 1, group_size)
        data[0].insert(insert_at + 2, local_size)
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_compute_pass_info_tabs(self, frame_idx: int, node_data: Node):
        """
        Generates all info tabs for a compute pass node.

        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data.

        Returns:
            TabsBlock: Tabs block containing all info tabs.
        """
        output_info_tab_block = self._generate_compute_and_rtp_output_info_tab(frame_idx, node_data, "compute_pass")
        basic_description_tab_block = self._generate_compute_basic_description_tab(frame_idx, node_data)
        dependency_info_tab_block = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab_block = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock([
            output_info_tab_block,
            basic_description_tab_block,
            dependency_info_tab_block,
            issue_info_tab_block
        ])

    def _generate_ngp_basic_description_tab(self, frame_idx: int, node_data: Node):
        """
        Generates Basic Description tab for data graph (NGP) passes.

        Shows Pipeline Count and Tensor Count instead of Group/Local Size.
        Indicates "Optical Flow" sub-type when optical_flow info is present.
        """
        header, data = self._generate_basic_description_data(frame_idx, node_data)

        insert_at = header.index("Resources") if "Resources" in header else len(header)

        dgp_info = node_data.extra_info.data_graph_pass

        # Show sub-type: Optical Flow vs Generic Data Graph
        sub_type = "Optical Flow" if (dgp_info and dgp_info.optical_flow) else "Generic"
        header.insert(insert_at, "DG Sub-type")
        data[0].insert(insert_at, sub_type)

        header.insert(insert_at + 1, "Pipeline Count")
        data[0].insert(insert_at + 1, len(node_data.pipelines))

        stage_resources = dgp_info.trigger_func_info.stage_resources if (dgp_info and dgp_info.trigger_func_info) else {}
        all_bindings = stage_resources.get("VK_SHADER_STAGE_ALL", [])
        tensor_count = sum(len(b.resources) for b in all_bindings)

        header.insert(insert_at + 2, "Tensor Count")
        data[0].insert(insert_at + 2, tensor_count)

        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_ngp_data_graph_stage_tabs(self, trigger_func_info, input_resource: dict, output_resource: dict, pipeline_shaders: List[str]) -> TabsBlock:
        """
        Generate descriptor tab for data graph passes.

        Unlike standard pipeline passes, data graph uses VK_SHADER_STAGE_ALL as the sole
        stage key. This generates a single "Data Graph" tab showing all tensor bindings.
        """
        shader_code_blocks = self._generate_shader_code(pipeline_shaders, include_spirv_assembly=True)
        descriptor_blocks = self._generate_shader_descriptor(trigger_func_info, input_resource, output_resource)
        descriptor_block = descriptor_blocks.get("VK_SHADER_STAGE_ALL")

        content = EmptyBlock()
        content = content + TextBlock("Shader Code", bold=True, paragraph=True)
        if shader_code_blocks:
            preferred_blocks = [shader_code_blocks[ext] for ext in (".spvasm", ".glsl") if ext in shader_code_blocks]
            remaining_blocks = [block for ext, block in shader_code_blocks.items() if ext not in (".spvasm", ".glsl")]
            content = content + CompositeBlock(preferred_blocks + remaining_blocks)
        else:
            content = content + TextBlock("No shader code available (ARM proprietary SPIR-V)", paragraph=True)
        if descriptor_block is not None:
            content = content + TextBlock("Descriptors", bold=True, paragraph=True) + descriptor_block
        else:
            content = content + TextBlock("Descriptors", bold=True, paragraph=True) + TextBlock("No descriptors available", paragraph=True)

        return TabsBlock([TabBlock(content=content, tab_title="Data Graph")])

    def _generate_ngp_pass_info_tabs(self, frame_idx: int, node_data: Node):
        """
        Generates all info tabs for a data graph (NGP) pass node.
        """
        output_info_tab_block = self._generate_compute_and_rtp_output_info_tab(frame_idx, node_data, "data_graph_pass")
        basic_description_tab_block = self._generate_ngp_basic_description_tab(frame_idx, node_data)
        dependency_info_tab_block = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab_block = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock([
            output_info_tab_block,
            basic_description_tab_block,
            dependency_info_tab_block,
            issue_info_tab_block
        ])

    def _generate_shader_code(self, pipeline_shaders, include_spirv_assembly: bool = False):
        """
        Generates shader code blocks for a pipeline.

        Args:
            pipeline_shaders (list): List of shader UIDs.
            include_spirv_assembly (bool): Whether to include lepus-generated .spvasm sources.
                                          For Data Graph passes, lepus disassembles ARM proprietary
                                          SPIR-V in-tree; services reads the resulting file directly.

        Returns:
            Dict[str, Block]: Maps file extension (e.g. ".vert", ".rgen") to its shader code ExpandBlock.
                              Only stages present in the pipeline are included.
        """
        shader_blocks: Dict[str, Block] = {}

        for shader_uid in pipeline_shaders:
            shader_paths = self.rp_result_data_parser.get_shader_paths(shader_uid)
            shader_md5 = self.rp_result_data_parser.get_shader_md5(shader_uid)

            for ext, shader_path_str in shader_paths.items():
                if ext == ".spvasm" and not include_spirv_assembly:
                    continue
                shader_path = Path(shader_path_str)
                md5_suffix = f"_{shader_md5}" if shader_md5 else ""
                shader_title = f"{shader_uid}{md5_suffix}{ext}"
                if shader_path.exists():
                    try:
                        with open(shader_path, 'r') as shader_file:
                            shader_code = shader_file.read()
                        if not shader_code:
                            continue
                        shader_blocks[ext] = ExpandBlock(
                            title=shader_title,
                            content=CodeBlock(code=shader_code, language=_shader_code_language(ext)),
                            expanded=False
                        )
                    except OSError:
                        pass

        return shader_blocks

    def _generate_draw_tab(self, draw_call_info: TriggerFuncInfo):
        """
        Generate draw call table for a graphics pass.
        """
        return TableBlock(
            headers=["GID", "Pipeline", "Api"],
            rows=[
                [draw_call_info.gid, draw_call_info.pipeline, draw_call_info.func_name]
            ]
        )

    def _generate_dispatch_table_block(self, dispatch_info: TriggerFuncInfo):
        """
        Generate dispatch call table for a compute pass.
        """
        return TableBlock(
            headers=["GID", "Pipeline", "Api"],
            rows=[
                [dispatch_info.gid, dispatch_info.pipeline, dispatch_info.func_name]
            ]
        )

    def _generate_dispatch_call_info(self, trigger_func_info: TriggerFuncInfo, pipeline_shaders: List[str], input_resource: dict, output_resource: dict, pipeline_info: Optional[Dict[str, Any]] = None):
        """
        Generate dispatch call info tabs for a compute pass.
        """
        return self._generate_pipeline_stage_tabs(trigger_func_info, pipeline_shaders, input_resource, output_resource, pipeline_info)

    def _generate_pass_dispatch_info(self, node_data: Node):
        """
        Generate dispatch info composite block for a compute pass node.
        """
        dispatch_header = HeadingBlock(
            level=2,
            text=TextBlock(node_data.extra_info.compute_pass.trigger_func_info.func_name)
        )
        dispatch_table_block = self._generate_dispatch_table_block(node_data.extra_info.compute_pass.trigger_func_info)
        trigger_func_info = node_data.extra_info.compute_pass.trigger_func_info
        pipeline_info = node_data.pipelines[trigger_func_info.pipeline]
        dispatch_info = self._generate_dispatch_call_info(
            trigger_func_info,
            pipeline_info["shaders"],
            node_data.input_resource,
            node_data.output_resource,
            pipeline_info
        )

        return CompositeBlock([
            dispatch_header,
            dispatch_table_block,
            dispatch_info
        ])

    def _generate_pass_data_graph_dispatch_info(self, node_data: Node):
        """
        Generate dispatch info composite block for a data graph (NGP) pass node.

        Unlike compute, data graph pipelines use VK_SHADER_STAGE_ALL for all tensor
        descriptor bindings and have no group/local size.
        Includes optical flow info table when optical_flow data is present.
        """
        dgp_info = node_data.extra_info.data_graph_pass
        if not dgp_info or not dgp_info.trigger_func_info:
            return EmptyBlock()
        trigger = dgp_info.trigger_func_info

        dispatch_header = HeadingBlock(level=2, text=TextBlock(trigger.func_name))
        dispatch_table_block = self._generate_dispatch_table_block(trigger)

        # Retrieve pipeline shaders defensively — ARM proprietary SPIRV may yield empty list.
        pipeline_entry = node_data.pipelines.get(trigger.pipeline, {})
        pipeline_shaders = pipeline_entry.get("shaders", [])
        stage_tabs = self._generate_ngp_data_graph_stage_tabs(trigger, node_data.input_resource, node_data.output_resource, pipeline_shaders)

        blocks = [dispatch_header, dispatch_table_block]

        # Optical Flow info section
        if dgp_info.optical_flow:
            of = dgp_info.optical_flow
            of_header = HeadingBlock(level=3, text=TextBlock("Optical Flow Info"))
            of_table = TableBlock(
                headers=["Property", "Value"],
                rows=[
                    ["Dispatch Flags", str(of.dispatch_flags)],
                    ["Mean Flow L1 Norm Hint", str(of.mean_flow_l1_norm_hint)],
                ]
            )
            blocks.append(of_header)
            blocks.append(of_table)

        blocks.append(stage_tabs)
        return CompositeBlock(blocks)

    def _generate_shader_descriptor(self, trigger_func_info: TriggerFuncInfo, input_resource: dict, output_resource: dict):
        """
        Generate shader descriptor tables for a trigger function.

        Returns:
            Dict[str, Block]: Maps VkShaderStage flag string to its descriptor TableBlock.
                              Only stages present in trigger_func_info.stage_resources are included.
        """
        header = ["set", "binding", "index", "uid", "type", "create_info"]

        stage_flag_to_row_data: Dict[str, list] = {}
        all_node_resources = {**input_resource, **output_resource}

        for stage_flag, binding_infos in trigger_func_info.stage_resources.items():
            for binding_info in binding_infos:
                for i, res_info in enumerate(binding_info.resources):
                    resource_entry = all_node_resources.get(res_info.uid, res_info.uid)
                    display = format_resource_display(res_info.uid, resource_entry)
                    descriptor_type = binding_info.descriptor_type or res_info.type
                    row = [
                        binding_info.set,
                        binding_info.binding,
                        i,
                        self._uid_to_block(res_info.uid, display),
                        descriptor_type,
                        TextBlock(str(res_info.create_info), paragraph=True)
                    ]
                    stage_flag_to_row_data.setdefault(stage_flag, []).append(row)

        return {
            flag: TableBlock(headers=header, rows=data)
            for flag, data in stage_flag_to_row_data.items()
            if data
        }

    def _format_constant_value(self, value: Any) -> TextBlock:
        if isinstance(value, (dict, list)):
            return TextBlock(json.dumps(value, ensure_ascii=False))
        return TextBlock(str(value))

    def _generate_push_constant_tables(self, trigger_func_info: TriggerFuncInfo) -> Dict[str, TableBlock]:
        tables: Dict[str, TableBlock] = {}
        for stage_flag, entries in (trigger_func_info.push_constants or {}).items():
            rows = [
                [
                    entry.get("type"),
                    entry.get("name"),
                    self._format_constant_value(entry.get("value"))
                ]
                for entry in entries
            ]
            if rows:
                tables[stage_flag] = TableBlock(headers=["type", "name", "value"], rows=rows)
        return tables

    def _generate_specialization_constant_tables(self, pipeline_info: Optional[Dict[str, Any]]) -> Dict[str, TableBlock]:
        tables: Dict[str, TableBlock] = {}
        specialization_constants = (pipeline_info or {}).get("specialization_constants", {})
        for stage_flag, entries in specialization_constants.items():
            rows = [
                [
                    entry.get("constant_id", entry.get("id")),
                    entry.get("name") or "None",
                    entry.get("type"),
                    self._format_constant_value(entry.get("value"))
                ]
                for entry in entries
            ]
            if rows:
                tables[stage_flag] = TableBlock(headers=["id", "name", "type", "value"], rows=rows)
        return tables

    def _generate_pipeline_stage_tabs(
        self,
        trigger_func_info: TriggerFuncInfo,
        pipeline_shaders: List[str],
        input_resource: dict,
        output_resource: dict,
        pipeline_info: Optional[Dict[str, Any]] = None,
    ) -> TabsBlock:
        """
        Generate shader stage tabs for any pipeline type.

        Iterates all known stages in display order, emitting one TabBlock per stage
        present in the pipeline. Tab titles use Pascal-case names from
        SHADER_STAGE_EXT_TO_DISPLAY.

        Args:
            trigger_func_info: Trigger function info containing stage descriptor resources.
            pipeline_shaders: List of shader UIDs for this pipeline.
            input_resource: Node input resources dict for reason lookup on descriptor uid.
            output_resource: Node output resources dict for reason lookup on descriptor uid.

        Returns:
            TabsBlock with one tab per present shader stage.
        """
        shader_code_blocks = self._generate_shader_code(pipeline_shaders)
        descriptor_blocks = self._generate_shader_descriptor(trigger_func_info, input_resource, output_resource)
        push_constant_blocks = self._generate_push_constant_tables(trigger_func_info)
        specialization_constant_blocks = self._generate_specialization_constant_tables(pipeline_info)

        tabs = []
        for ext, display_name in SHADER_STAGE_EXT_TO_DISPLAY.items():
            code_block = shader_code_blocks.get(ext)
            flag = next((f for f, e in SHADER_STAGE_FLAG_TO_EXT.items() if e == ext), None)
            descriptor_block = descriptor_blocks.get(flag) if flag else None
            push_constant_block = push_constant_blocks.get(flag) if flag else None
            specialization_constant_block = specialization_constant_blocks.get(flag) if flag else None

            if code_block is None and descriptor_block is None and push_constant_block is None and specialization_constant_block is None:
                continue

            content = EmptyBlock()
            if code_block is not None:
                content = content + TextBlock("Shader Code", bold=True, paragraph=True) + code_block
            else:
                content = content + TextBlock("Shader Code", bold=True, paragraph=True) + TextBlock("No shader code available", paragraph=True)
            
            if descriptor_block is not None:
                content = content + TextBlock("Descriptors", bold=True, paragraph=True) + descriptor_block

            if push_constant_block is not None:
                content = content + TextBlock("Push Constants", bold=True, paragraph=True) + push_constant_block

            if specialization_constant_block is not None:
                content = content + TextBlock("Specialization Constants", bold=True, paragraph=True) + specialization_constant_block
            
            tabs.append(TabBlock(content=content, tab_title=display_name))

        return TabsBlock(tabs)

    def _generate_draw_stage_tabs(self, draw_call_info: TriggerFuncInfo, pipeline_shaders: List[str], input_resource: dict, output_resource: dict, pipeline_info: Optional[Dict[str, Any]] = None):
        """
        Generate draw stage info tabs for a graphics pass.
        """
        return self._generate_pipeline_stage_tabs(draw_call_info, pipeline_shaders, input_resource, output_resource, pipeline_info)

    def _generate_pass_draw_info(self, node_data: Node):
        """
        Generate composite block for all draw calls in a graphics pass node.
        """
        draw_call_details = []
        for trigger_func_info in node_data.extra_info.graphics_pass.trigger_func_infos:
            draw_call_header = HeadingBlock(
                level=2,
                text=TextBlock(f"{trigger_func_info.func_name}")
            )
            draw_table_block = self._generate_draw_tab(trigger_func_info)
            pipeline_info = node_data.pipelines[trigger_func_info.pipeline]
            draw_stage_tabs = self._generate_draw_stage_tabs(
                trigger_func_info,
                pipeline_info["shaders"],
                node_data.input_resource,
                node_data.output_resource,
                pipeline_info
            )

            draw_call_details.append(draw_call_header)
            draw_call_details.append(draw_table_block)
            draw_call_details.append(draw_stage_tabs)

        return CompositeBlock(draw_call_details)

    def _generate_generic_basic_description_tab(self, frame_idx: int, node_data: Node):
        """
        Generate Basic Description tab for generic passes.
        """
        header, data = self._generate_basic_description_data(frame_idx, node_data)
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _format_barrier_info_for_table(self, barrier_infos: Optional[List[BarrierInfo]]) -> Block:
        """Formats node barrier infos into a single table cell block.

        Barrier nodes can have multiple BarrierInfo entries; keep their original
        order and present them compactly.
        """
        if not barrier_infos:
            return TextBlock("None", paragraph=True)

        def _fmt_one(idx: int, info: BarrierInfo) -> Block:
            lines: List[Block] = [TextBlock(f"#{idx}\n**type**: {getattr(info, 'type', None)}")]
            src_stage = getattr(info, 'src_stage_mask', None)
            dst_stage = getattr(info, 'dst_stage_mask', None)
            src_access = getattr(info, 'src_access_mask', None)
            dst_access = getattr(info, 'dst_access_mask', None)
            if src_stage is not None or dst_stage is not None:
                lines.append(TextBlock(f"**stages**: src={src_stage}, dst={dst_stage}"))
            if src_access is not None or dst_access is not None:
                lines.append(TextBlock(f"**access**: src={src_access}, dst={dst_access}"))

            dep_flags = getattr(info, 'dependency_flags', None)
            if dep_flags not in (None, 0):
                lines.append(TextBlock(f"**dependency_flags**: {dep_flags}"))

            res = getattr(info, 'resource', None)
            res_type = getattr(info, 'resource_type', None)
            if res or res_type:
                res_text = f"{res} ({res_type})"
                res_block = self._uid_to_block(res, res_text)
                lines.append(TextBlock("**resource**: ") + res_block)

            old_layout = getattr(info, 'old_layout', None)
            new_layout = getattr(info, 'new_layout', None)
            if old_layout or new_layout:
                lines.append(TextBlock(f"**layout**: old={old_layout}, new={new_layout}"))

            aspect = getattr(info, 'aspect_mask', None)
            base_mip = getattr(info, 'base_mip_level', None)
            level_count = getattr(info, 'level_count', None)
            base_layer = getattr(info, 'base_array_layer', None)
            layer_count = getattr(info, 'layer_count', None)
            if level_count and level_count == 0xFFFFFFFF:
                level_count = "VK_REMAINING_MIP_LEVELS"
            if layer_count and layer_count == 0xFFFFFFFF:
                layer_count = "VK_REMAINING_ARRAY_LAYERS"
            if any(v is not None for v in (aspect, base_mip, level_count, base_layer, layer_count)):
                lines.append(
                    TextBlock(
                        "**subresource**: "
                        f"aspect={aspect}, mip={base_mip}+{level_count}, layer={base_layer}+{layer_count}"
                    )
                )

            offset = getattr(info, 'offset', None)
            size = getattr(info, 'size', None)
            if offset is not None or size is not None:
                lines.append(TextBlock(f"**buffer_range**: offset={offset}, size={size}"))

            return CompositeBlock(lines, delimiter="\n")

        blocks = [_fmt_one(i, bi) for i, bi in enumerate(barrier_infos)]
        return CompositeBlock(blocks, delimiter="\n\n")

    def _generate_barrier_basic_description_tab(self, frame_idx: int, node_data: Node) -> TabBlock:
        """Generate Basic Description tab for barrier nodes.

        Based on generic pass description, but adds an extra 'Sync Info' column
        containing the node's barrier_infos list in order.
        """
        header, data = self._generate_basic_description_data(frame_idx, node_data, include_resources=False)
        header.append("Sync Info")
        data[0].append(self._format_barrier_info_for_table(getattr(node_data, 'barrier_infos', None)))
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_ray_tracing_pass_info_tabs(self, frame_idx: int, node_data: Node):
        """
        Generate all info tabs for a ray tracing pass node.
        """
        output_info_tab_block = self._generate_compute_and_rtp_output_info_tab(frame_idx, node_data, "raytracing_pass")
        basic_description_tab_block = self._generate_rtp_basic_description_tab(frame_idx, node_data)
        dependency_info_tab_block = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab_block = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock([
            output_info_tab_block,
            basic_description_tab_block,
            dependency_info_tab_block,
            issue_info_tab_block
        ])

    def _generate_pass_rtp_info(self, node_data: Node):
        """
        Generate composite block for ray tracing pass info.
        """
        trigger_func_info = node_data.extra_info.rtp_pass.trigger_func_info
        rtp_header = HeadingBlock(
            level=2,
            text=TextBlock(trigger_func_info.func_name)
        )
        rtp_table_block = self._generate_dispatch_table_block(trigger_func_info)
        rtp_stage_tabs = self._generate_pipeline_stage_tabs(
            trigger_func_info,
            node_data.pipelines[trigger_func_info.pipeline]["shaders"],
            node_data.input_resource,
            node_data.output_resource,
            node_data.pipelines[trigger_func_info.pipeline]
        )

        return CompositeBlock([
            rtp_header,
            rtp_table_block,
            rtp_stage_tabs,
        ])

    def _generate_misc_pass_info_tabs(self, frame_idx: int, node_data: Node):
        """
        Generate info tabs for miscellaneous pass nodes.
        """
        basic_description_tab_block = self._generate_generic_basic_description_tab(frame_idx, node_data)
        dependency_info_tab_block = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab_block = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock([
            basic_description_tab_block,
            dependency_info_tab_block,
            issue_info_tab_block,
        ])

    def _generate_host_sync_basic_description_tab(self, frame_idx: int, node_data: Node) -> TabBlock:
        header, data = self._generate_basic_description_data(frame_idx, node_data, include_resources=False)
        return TabBlock(tab_title="Basic Description", content=TableBlock(headers=header, rows=data))

    def _generate_host_sync_info_tabs(self, frame_idx: int, node_data: Node) -> TabsBlock:
        """HostSync pass has no dependency info tab and no issue info tab."""
        return TabsBlock([
            self._generate_host_sync_basic_description_tab(frame_idx, node_data),
        ])

    def _generate_host_write_info_tabs(self, frame_idx: int, node_data: Node) -> TabsBlock:
        """HostWrite pass: basic description, dependency info, and issues."""
        basic_description_tab_block = self._generate_generic_basic_description_tab(frame_idx, node_data)
        dependency_info_tab_block = self._generate_dependency_info_tab(frame_idx, node_data)
        issue_info_tab = self._generate_issue_info_tab(frame_idx, node_data)

        return TabsBlock([
            basic_description_tab_block,
            dependency_info_tab_block,
            issue_info_tab,
        ])

    def _generate_barrier_info_tabs(self, frame_idx: int, node_data: Node):
        """Generate info tabs for barrier nodes.

        Keeps the same tab set as misc passes, but enhances the Basic Description
        table with a 'Sync Info' column listing barrier infos.
        """
        basic_description_tab_block = self._generate_barrier_basic_description_tab(frame_idx, node_data)
        return TabsBlock([
            basic_description_tab_block,
        ])

    def _generate_renderpass_page(self, frame_idx: int, node_data: Node):
        """
        Generate a markdown page for a single renderpass node.
        Returns:
            PageBlock block
        """
        if "graphics_pipeline" in node_data.flags:
            pass_info_tabs = self._generate_graphics_pass_info_tabs(frame_idx, node_data)
            trigger_func_info = self._generate_pass_draw_info(node_data)
        elif "compute_pipeline" in node_data.flags:
            pass_info_tabs = self._generate_compute_pass_info_tabs(frame_idx, node_data)
            trigger_func_info = self._generate_pass_dispatch_info(node_data)
        elif "data_graph_dispatch" in node_data.flags:
            pass_info_tabs = self._generate_ngp_pass_info_tabs(frame_idx, node_data)
            trigger_func_info = self._generate_pass_data_graph_dispatch_info(node_data)
        elif "ray_tracing_pipeline" in node_data.flags:
            pass_info_tabs = self._generate_ray_tracing_pass_info_tabs(frame_idx, node_data)
            trigger_func_info = self._generate_pass_rtp_info(node_data)
        elif "barrier" in node_data.flags:
            pass_info_tabs = self._generate_barrier_info_tabs(frame_idx, node_data)
            trigger_func_info = EmptyBlock()
        elif "host_sync" in node_data.flags:
            pass_info_tabs = self._generate_host_sync_info_tabs(frame_idx, node_data)
            trigger_func_info = EmptyBlock()
        elif "host_write" in node_data.flags:
            pass_info_tabs = self._generate_host_write_info_tabs(frame_idx, node_data)
            trigger_func_info = EmptyBlock()
        else:
            pass_info_tabs = self._generate_misc_pass_info_tabs(frame_idx, node_data)
            trigger_func_info = EmptyBlock()
    
        # TODO: The get_node_padding_index should be replaced with a debug marker object name in the future.
        pass_id_str = self.rp_result_data_parser.get_node_padding_index(frame_idx, node_data.index)
        pass_name = f"Pass {pass_id_str}"
        metadata = {"weight": node_data.index}
        # Emit the pass-type color as a per-page param so the sidebar can apply it
        # as an inline border on the element. This replaces a generated stylesheet
        # of 1-per-pass `a[href*=...]` substring selectors, whose style recalc cost
        # is O(selectors x links) and made large reports take seconds per click.
        sidebar_color = self.rp_result_data_parser.get_pass_color(frame_idx, node_data.index)
        if isinstance(sidebar_color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", sidebar_color):
            metadata["sidebar_color"] = sidebar_color
        if self.debug_marker_parser and self.debug_marker_parser.has_debug_marker_data():
            rp_object_name = self.debug_marker_parser.get_marker_object_name_by_uid(node_data.renderpass)
            if rp_object_name:
                pass_name += f" ({rp_object_name})"
            marker_regions = self.debug_marker_parser.get_containing_region_hierarchy(*self.rp_result_data_parser.get_node_gids(frame_idx, node_data.index))
            if marker_regions:
                metadata["debug"] = {
                    "markerPath": marker_regions
                }
        base_pass_type = self.rp_result_data_parser.get_pass_name(frame_idx, node_data.index)
        base_pass_type = _display_pass_name(base_pass_type, node_data)

        page_block = PageBlock(
            title=f"{pass_name} ({base_pass_type})",
            path=CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.fill(['/', f'frame_{frame_idx}/pass_{pass_id_str}.md']),
            content_blocks=[
                pass_info_tabs,
                trigger_func_info
            ],
            metadata=metadata
        )

        return page_block
    
class RenderpassTableGenerator:
    """
    Generates overview tables for renderpass frames.

    Methods:
        generate_page_with_table(): Generate overview page for a frame.
        ... (other helpers for table rows)
    """
    def __init__(
        self,
        rp_result_data_parser: RpResultDataParser,
        debug_marker_parser: DebugMarkerParser,
        hugo_entry: Directory,
        footprint_parser: ResourceFootprintParser | None = None,
        snapshot_source_info: Optional[str] = None,
    ):
        """
        Initialize RenderpassTableGenerator.
        Args:
            rp_result_data_parser (RpResultDataParser): Parser for renderpass results.
            debug_marker_parser (DebugMarkerParser): Parser for debug markers.
            hugo_entry : Entry to hugo.
            footprint_parser: Optional resource footprint parser.
            snapshot_source_info: Optional note shown at the top of each frame
                table identifying the snapshot source (device / GPU / DDK).
        """
        self.rp_result_data_parser = rp_result_data_parser
        self.debug_marker_parser = debug_marker_parser
        self.hugo_entry = hugo_entry
        self.footprint_parser = footprint_parser
        self.snapshot_source_info = snapshot_source_info

    def _get_display_pass_name(self, frame_id: int, node: Node) -> str:
        """Return display pass name, preserving DataGraph identity for optical flow passes."""
        return _display_pass_name(self.rp_result_data_parser.get_pass_name(frame_id, node.index), node)

    def _collect_resource_info_block(self, resources: dict) -> Block:
        """Render resource uid list as text or links.

        If self.footprint_parser is available and can provide a link for a uid,
        render that uid as a LinkBlock (text remains the uid). Otherwise, fall
        back to plain text.
        """
        resources = resources or {}

        img_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "image"]
        buf_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "buffer"]
        as_buf_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "as"]
        tensor_res_uids = [uid for uid, res_entry in resources.items() if get_resource_type(res_entry) == "tensor"]

        blocks: List[Block] = []
        if img_res_uids:
            blocks.append(TextBlock("image:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in img_res_uids])
        if buf_res_uids:
            blocks.append(TextBlock("buffer:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in buf_res_uids])
        if as_buf_res_uids:
            blocks.append(TextBlock("as:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in as_buf_res_uids])
        if tensor_res_uids:
            blocks.append(TextBlock("tensor:"))
            blocks.extend([self._uid_to_block(uid, format_resource_display(uid, resources[uid])) for uid in tensor_res_uids])

        return CompositeBlock(blocks, delimiter="\n") if blocks else TextBlock("None")

    def _uid_to_block(self, uid: Any, link_text: Optional[str] = None) -> Block:
        """Render an id/uid/handle as a LinkBlock when possible.

        This is the overview-table counterpart of RenderpassReportGenerator._uid_to_block.
        """
        if uid is None:
            return TextBlock(link_text or "None")

        uid_str = str(uid)
        text = link_text or uid_str

        if self.footprint_parser:
            try:
                url = self.footprint_parser.get_link(uid_str)
            except Exception:
                url = None
            if url:
                return LinkBlock(url=url, text=text, inline=True)

        return TextBlock(text)
    
    def generate_page_with_table(self, frame_id: int, nodes: List[Node], submissions: List[Submission]) -> PageBlock:
        """
        Generate overview page with table for a frame.
        Returns:
            PageBlock block
        """
        def get_pass_name_with_marker(frame_id: int, node: Node) -> str:
            pass_name = f"Pass {self.rp_result_data_parser.get_node_padding_index(frame_id, node.index)}"
            if self.debug_marker_parser and self.debug_marker_parser.has_debug_marker_data():
                rp_object_name = self.debug_marker_parser.get_marker_object_name_by_uid(node.renderpass)
                if rp_object_name:
                    return f"{pass_name} ({rp_object_name})"
            return pass_name

        submissions_table = self._generate_submissions_table(frame_id, submissions)

        passes_table = TableBlock(
            headers=["Pass ID", "Pass Name", "Images", "FBO / Dispatch Description", "Shaders", "Basic Description", "Issues"],
            rows=[
                [
                    LinkBlock(url=f"/renderpass/frame_{frame_id}/pass_{self.rp_result_data_parser.get_node_padding_index(frame_id, node.index)}.md", text=get_pass_name_with_marker(frame_id, node)),
                    self._get_display_pass_name(frame_id, node),
                    self._generate_node_images(frame_id, node),
                    self._generate_node_fbo_dispatch_description(frame_id, node),
                    self._generate_node_shaders(node),
                    self._generate_node_basic_description(frame_id, node),
                    self._generate_node_issues(frame_id, node)
                ]
                for node in nodes
            ],
            include_columns=["Pass ID", "Pass Name", "Images", "Shaders", "Basic Description", "Issues"],
            colfilter=True
        )
        return PageBlock(
            title=f"Frame {frame_id}",
            path=f"/renderpass/frame_{frame_id}/_index.md",
            content_blocks=[
                HeadingBlock(level=2, text=TextBlock("Submissions")),
                submissions_table,
                HeadingBlock(level=2, text=TextBlock("Passes")),
                *([TextBlock(self.snapshot_source_info, paragraph=True)] if self.snapshot_source_info else []),
                ExpandCollapseBlock(),
                passes_table
            ],
            metadata={
                "toc": False
            }
        )

    def _node_flags(self, node: Node) -> List[str]:
        if not getattr(node, 'flags', None):
            return []
        if isinstance(node.flags, str):
            return [flag.strip() for flag in node.flags.split("|") if flag.strip()]
        # Fallback for unexpected types
        try:
            return list(node.flags)
        except Exception:
            return []

    def _generate_node_pass_name(self, frame_id: int, node: Node) -> Block:
        """Generate Pass Name cell.

        For graphics/compute/ray tracing passes, the pass name becomes expandable and shows trigger function(s)
        with gid/pipeline info, matching the previous UI behavior.
        """
        pass_name = self.rp_result_data_parser.get_pass_name(frame_id, node.index)
        flags = self._node_flags(node)

        def make_trigger_info_block(trigger_func_info: TriggerFuncInfo) -> ExpandBlock:
            text = f"gid: {trigger_func_info.gid}\n" + f"pipeline {trigger_func_info.pipeline}"
            return ExpandBlock(
                title=f"{trigger_func_info.func_name}",
                content=TextBlock(text, paragraph=True),
                expanded=False
            )

        if "graphics_pipeline" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'graphics_pass', None):
            triggers = getattr(node.extra_info.graphics_pass, 'trigger_func_infos', []) or []
            trigger_blocks = [make_trigger_info_block(t) for t in triggers]
            return ExpandBlock(title=pass_name, content=CompositeBlock(trigger_blocks, delimiter=""), expanded=False) if trigger_blocks else TextBlock(pass_name, paragraph=True)

        if "compute_pipeline" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'compute_pass', None):
            t = getattr(node.extra_info.compute_pass, 'trigger_func_info', None)
            return ExpandBlock(title=pass_name, content=make_trigger_info_block(t), expanded=False) if t else TextBlock(pass_name, paragraph=True)

        if "data_graph_dispatch" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'data_graph_pass', None):
            t = getattr(node.extra_info.data_graph_pass, 'trigger_func_info', None)
            return ExpandBlock(title=pass_name, content=make_trigger_info_block(t), expanded=False) if t else TextBlock(pass_name, paragraph=True)

        if "ray_tracing_pipeline" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'rtp_pass', None):
            t = getattr(node.extra_info.rtp_pass, 'trigger_func_info', None)
            return ExpandBlock(title=pass_name, content=make_trigger_info_block(t), expanded=False) if t else TextBlock(pass_name, paragraph=True)

        return TextBlock(pass_name, paragraph=True)

    def _generate_submissions_table(self, frame_id: int, submissions: List[Submission]) -> TableBlock:
        """Generate a submissions summary table for a frame."""
        headers = ["ID", "GID", "Details"]
        if not submissions:
            return TableBlock(headers=headers, rows=[[TextBlock("None", paragraph=True), TextBlock("None", paragraph=True), TextBlock("None", paragraph=True)]])

        rows = []
        for submission_index, sub in enumerate(submissions):
            anchor = AnchorBlock(anchor_id=f"submission-idx-{submission_index}")
            pass_count = self.rp_result_data_parser.get_submission_pass_count(frame_id, submission_index)
            details = (
                f"pass_count: {pass_count}\n"
                f"cmd_buffer_count: {sub.cmd_buffer_count}\n"
                f"queue: {sub.queue}\n"
                f"fence: {sub.fence}"
            )
            rows.append([
                CompositeBlock([anchor, TextBlock(str(sub.id), paragraph=True)], delimiter=""),
                TextBlock(str(sub.gid), paragraph=True),
                TextBlock(details, paragraph=True),
            ])
        return TableBlock(headers=headers, rows=rows)

    def _generate_node_images(self, frame_id: int, node: Node) -> Block:
        """
        Generate image block for node thumbnails.
        """
        images = self.rp_result_data_parser.get_snapshots(frame_id, node.index)
        image_blocks = []
        for img in images:
            # Get the thumbnail path
            image_blocks.append(ImageBlock(CoreAnalyzerFilePattern.THUMBNAILS.value.fill(["/", os.path.splitext(os.path.basename(img))[0]])))
        return CompositeBlock(image_blocks) if image_blocks else EmptyBlock()

    def _attachment_desc_block(self, hdl: str, desc, resolution: str) -> 'CompositeBlock':
        """Build a CompositeBlock for a single attachment descriptor row.

        Args:
            hdl (str): Image handle UID string.
            desc (ImageRenderInfo): Attachment render info.
            resolution (str): Resolution string for display.

        Returns:
            CompositeBlock: Formatted attachment description block.
        """
        lines = []
        lines += [
            CompositeBlock([TextBlock("image handle: "), self._uid_to_block(hdl)], delimiter=""),
            TextBlock(f"mip: {desc.mip}"),
            TextBlock(f"layer: {desc.layer}"),
            TextBlock(f"resolution: {resolution}"),
            TextBlock(f"format: {desc.format}"),
            TextBlock(f"load op: {desc.load_op}"),
            TextBlock(f"store op: {desc.store_op}"),
            TextBlock(f"stencil load op: {desc.stencil_load_op}"),
            TextBlock(f"stencil store op: {desc.stencil_store_op}"),
        ]
        if desc.clear_value is not None:
            lines.append(TextBlock(f"clear value: {desc.clear_value}"))

        lines.append(TextBlock("\n"))
        return CompositeBlock(lines, delimiter="\n")

    def _generate_node_fbo_dispatch_description(self, frame_id: int, node: Node) -> Block:
        """Generate per-pass FBO / Dispatch Description summary for overview table."""
        flags = self._node_flags(node)

        # Graphics: use attachment description text (same content as Output Info tab).
        if "graphics_pipeline" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'graphics_pass', None):
            extra_info = node.extra_info
            img_render_infos = extra_info.graphics_pass.output_info.render_target_infos
            desc_blocks = []
            resolution = extra_info.graphics_pass.output_info.resolution
            for hdl, descs in img_render_infos.items():
                for desc in descs:
                    desc_blocks.append(self._attachment_desc_block(hdl, desc, resolution))
            return CompositeBlock(desc_blocks) if desc_blocks else EmptyBlock()

        # Compute / RTP / DataGraph: summarize storage images based on snapshot filename patterns.
        if ("compute_pipeline" in flags) or ("ray_tracing_pipeline" in flags) or ("data_graph_dispatch" in flags):
            if "compute_pipeline" in flags:
                pass_type = "compute_pass"
            elif "ray_tracing_pipeline" in flags:
                pass_type = "raytracing_pass"
            else:
                pass_type = "data_graph_pass"
            try:
                regex = re.compile(COMPUTE_RTP_PATTERN_TEMPLATE.format(
                    frame=frame_id,
                    pid=node.api_ordered_pass_id,
                    ptype=pass_type
                ))
            except Exception:
                return EmptyBlock()

            info = defaultdict(lambda: {
                "format": None,
                "resolution": None,
                "mips": set(),
                "layers": set(),
            })

            snapshot_files = self.rp_result_data_parser.get_snapshots(frame_id, node.index)
            for snapshot_file in snapshot_files:
                basename = os.path.basename(snapshot_file)
                match = regex.match(basename)
                if not match:
                    continue
                idx, fmt, mip, layer, res = match.groups()
                rec = info[idx]
                if rec["format"] is None:
                    rec["format"] = fmt
                    rec["resolution"] = res
                rec["mips"].add(mip)
                rec["layers"].add(layer)

            desc_blocks = []
            for idx in sorted(info.keys(), key=lambda x: int(x)):
                rec = info[idx]
                text = (
                    f"format: {rec['format']}\n"
                    f"resolution: {rec['resolution']}\n"
                    f"mip count: {len(rec['mips'])}\n"
                    f"layer count: {len(rec['layers'])}"
                )
                desc_blocks.append(TextBlock(text, paragraph=True))

            return CompositeBlock(desc_blocks) if desc_blocks else EmptyBlock()

        return EmptyBlock()
    
    def _generate_node_shaders(self, node: Node) -> Block:
        """
        Generate shader info block for a node.
        """
        if len(node.pipelines) == 0:
            return EmptyBlock()
        pipeline_blocks = []
        for pipeline_hdl, pipeline in node.pipelines.items():
            shader_blocks = []
            for shader_uid in pipeline.get("shaders", []):
                shader_paths = self.rp_result_data_parser.get_shader_paths(shader_uid)
                shader_md5 = self.rp_result_data_parser.get_shader_md5(shader_uid)

                for ext, shader_path_str in shader_paths.items():
                    shader_title = f"{shader_uid}_{shader_md5}{ext}"

                    if shader_path_str and os.path.exists(shader_path_str):
                        try:
                            with open(shader_path_str, 'r') as shader_file:
                                shader_code = shader_file.read()
                            shader_blocks.append(
                                ExpandBlock(
                                    title=shader_title,
                                    content=CodeBlock(code=shader_code, language="glsl"),
                                    expanded=False
                                )
                            )
                        except Exception:
                            shader_blocks.append(TextBlock(shader_title, paragraph=True))
                    else:
                        shader_blocks.append(TextBlock(shader_title, paragraph=True))

            # If a pipeline has no shader content, treat it as empty for the table cell.
            if shader_blocks:
                pipeline_blocks.append(
                    ExpandBlock(
                        content=CompositeBlock(shader_blocks, delimiter=""),
                        title=f"pipeline {pipeline_hdl}",
                        expanded=True
                    )
                )
        return CompositeBlock(pipeline_blocks, delimiter="\n\n") if pipeline_blocks else EmptyBlock()

    def _collect_resource_info(self, resources: dict) -> str:
        img_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "image"]
        buf_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "buffer"]
        as_buf_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "as"]
        tensor_res_hdls = [hdl for hdl, res_entry in resources.items() if get_resource_type(res_entry) == "tensor"]
        text = ""
        if img_res_hdls:
            text += "image: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in img_res_hdls) + "\n"
        if buf_res_hdls:
            text += "buffer: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in buf_res_hdls) + "\n"
        if as_buf_res_hdls:
            text += "as: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in as_buf_res_hdls) + "\n"
        if tensor_res_hdls:
            text += "tensor: \n" + "\n".join(format_resource_display(hdl, resources[hdl]) for hdl in tensor_res_hdls) + "\n"
        return text

    def _generate_node_basic_description(self, frame_id: int, node: Node) -> CompositeBlock:
        """
        Generate basic description block for a node.
        """
        flags = self._node_flags(node)
        blocks = []

        line_blocks: List[Block] = [
            TextBlock(f"Begin GID: {node.begin_gid}", paragraph=True),
            TextBlock(f"End GID: {node.end_gid}", paragraph=True),
        ]

        if ("host_sync" not in flags) and ("host_write" not in flags) and ("barrier" not in flags):
            line_blocks.append(TextBlock(f"Command buffer begin id: {node.cmd_buf_begin_id}", paragraph=True))
            line_blocks.append(TextBlock(f"Command buffer pass id: {node.cmd_buf_pass_id}", paragraph=True))
            line_blocks.append(
                CompositeBlock(
                    blocks=[
                        TextBlock("Slice Config: "),
                        LinkBlock(
                            url=RenderpassReportGenerator._slice_config_url(frame_id, node.index),
                            text="Slice Config JSON",
                            inline=True,
                        ),
                    ],
                    delimiter="",
                )
            )

        if any(f in flags for f in ("graphics_pipeline", "compute_pipeline", "ray_tracing_pipeline", "data_graph_dispatch")):
            line_blocks.append(TextBlock(f"Pipeline Count: {len(node.pipelines)}", paragraph=True))

        submission_index = getattr(node, 'submission', None)
        if submission_index is not None:
            line_blocks.append(
                CompositeBlock(
                    [
                        TextBlock("Submission: "),
                        LinkBlock(url=f"#submission-idx-{submission_index}", text=str(submission_index), inline=True),
                    ],
                    delimiter="",
                )
            )

        host_sync = getattr(node, 'host_sync_info', None)
        if host_sync is not None:
            scope = getattr(host_sync, 'scope', None)
            queue = getattr(host_sync, 'queue', None)
            fences = [str(f) for f in (getattr(host_sync, 'fences', None) or []) if f is not None]
            line_blocks.append(TextBlock(f"Sync Info: scope={scope}, queue={queue}", paragraph=True))
            if fences:
                line_blocks.append(TextBlock("Fences: " + "\n".join(fences), paragraph=True))

        if "graphics_pipeline" in flags and getattr(node, 'extra_info', None) and getattr(node.extra_info, 'graphics_pass', None):
            extra = node.extra_info.graphics_pass.output_info
            line_blocks.append(TextBlock(f"Resolution: {extra.resolution}", paragraph=True))
            line_blocks.append(TextBlock(f"Draw Count: {extra.draw_call_count}", paragraph=True))

        blocks.append(CompositeBlock(line_blocks, delimiter="\n"))

        if ("barrier" not in flags) and ("host_sync" not in flags):
            resources = ExpandBlock(title="Resources", content=EmptyBlock(), expanded=False)
            resources.content = CompositeBlock([
                TextBlock("Input resources:", bold=True, paragraph=True),
                self._collect_resource_info_block(node.input_resource),
                TextBlock("Output resources:", bold=True, paragraph=True),
                self._collect_resource_info_block(node.output_resource),
            ])
            blocks.append(resources)

        return CompositeBlock(blocks)
    
    def _generate_node_issues(self, frame_id: int, node: Node) -> Block:
        issue_detector_parser = self.rp_result_data_parser.issue_detector_parser
        if not issue_detector_parser.has_issue:
            return EmptyBlock()

        issues_dict = issue_detector_parser.get_node_issue(frame_id, node)
        if not issues_dict:
            return EmptyBlock()

        issue_blocks = []
        for issue_type, issue_description in issues_dict.items():
            formatted_type = issue_type.replace('_', ' ').title()
            if issue_type == "warning_storage_images":
                content = self._build_table_warning_storage_block(node)
            elif issue_type == "barrier_validation":
                content = self._build_table_barrier_block(frame_id, node)
            else:
                content = TextBlock(issue_description, paragraph=True)
            issue_blocks.append(
                ExpandBlock(title=formatted_type, content=content, expanded=False)
            )

        return CompositeBlock(issue_blocks) if issue_blocks else EmptyBlock()

    def _build_table_warning_storage_block(self, node: Node) -> Block:
        """Build warning storage image block with links for frame-level table."""
        issue_detector = self.rp_result_data_parser.issue_detector_parser
        uids = issue_detector.get_node_warning_image_uids(node)
        if not uids:
            return TextBlock(issue_detector.check_warning_storage_imgs(node.index), paragraph=True)

        blocks = [TextBlock("Images created with VK_IMAGE_USAGE_STORAGE_BIT flag but not stored in shader:", paragraph=True)]
        for uid in uids:
            img_block = TextBlock(uid)
            if self.footprint_parser:
                link = self.footprint_parser.get_image_link(uid)
                if link:
                    img_block = LinkBlock(url=link, text=uid, inline=True)
            blocks.append(img_block)
        return CompositeBlock(blocks)

    def _build_table_barrier_block(self, frame_id: int, node: Node) -> Block:
        """Build barrier validation block with links for frame-level table."""
        issue_detector = self.rp_result_data_parser.issue_detector_parser
        structured = issue_detector.get_node_barrier_issues_structured(frame_id, node.index)
        if not structured:
            text = issue_detector.get_node_validation_issue(frame_id, node.index)
            return TextBlock(text, paragraph=True)

        blocks = []
        for entry in structured:
            src_cell = TextBlock(f"F{entry['src_frame']}:Pass{entry['src_node']}")
            dst_cell = TextBlock(f"F{entry['dst_frame']}:Pass{entry['dst_node']}")
            if entry["src_frame"] in self.rp_result_data_parser.target_frames:
                pad_idx = self.rp_result_data_parser.get_node_padding_index(entry["src_frame"], entry["src_node"])
                src_cell = LinkBlock(
                    url=f"/renderpass/frame_{entry['src_frame']}/pass_{pad_idx}/",
                    text=f"F{entry['src_frame']}:Pass{entry['src_node']}",
                    inline=True
                )
            if entry["dst_frame"] in self.rp_result_data_parser.target_frames:
                pad_idx = self.rp_result_data_parser.get_node_padding_index(entry["dst_frame"], entry["dst_node"])
                dst_cell = LinkBlock(
                    url=f"/renderpass/frame_{entry['dst_frame']}/pass_{pad_idx}/",
                    text=f"F{entry['dst_frame']}:Pass{entry['dst_node']}",
                    inline=True
                )

            resource_cell = TextBlock(entry["resource"])
            if self.footprint_parser:
                res_link = (self.footprint_parser.get_image_link(entry["resource"])
                            or self.footprint_parser.get_buffer_link(entry["resource"])
                            or self.footprint_parser.get_as_link(entry["resource"]))
                if res_link:
                    resource_cell = LinkBlock(url=res_link, text=entry["resource"], inline=True)

            blocks.append(CompositeBlock([
                src_cell, TextBlock(" → "), dst_cell,
                TextBlock(" ("), resource_cell, TextBlock(f"): {entry['reason']}")
            ], delimiter=""))
        return CompositeBlock(blocks)

class RenderPassOverViewGenerator:
    def __init__(self, rp_result_data_parser: RpResultDataParser, file_bundle : FileBundle):
        self.rp_result_data_parser = rp_result_data_parser
        self.file_bundle = file_bundle
        self.hugo_static_root_path = self.file_bundle.get_bundle_entry().join(HugoFilePattern.STATIC_FILES.value.flag)

    def generate_renderpass_overview(self):
        shader_file = self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.SHADER_LINK.value)[0]
        return PageBlock(
            title="Renderpass Analyzer",
            path=CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.fill(["/", "_index.md"]),
            content_blocks=[
                HeadingBlock("Renderpass Information", level=2),
                self._generate_thumbnail_blocks(),
                HeadingBlock("Shaders", level=3),
                AttachmentBlock(
                    file_path='/' + os.path.relpath(shader_file.absolute_path, self.hugo_static_root_path),
                    display_name="Download the shader package (tar.gz)"
                ),
                HeadingBlock("Details", level=3),
                CompositeBlock(
                    blocks=[LinkBlock(CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.fill(["/", f"frame_{frame_id}/"]), f"Click to view the details of frame {frame_id}") for frame_id in self.rp_result_data_parser.target_frames],
                ),
                self._generate_dependency_graphs(self.rp_result_data_parser.target_frames),
            ]
        )
    
    def _generate_dependency_graphs(self, target_frames: List):
        graph_blocks = CompositeBlock([])
        graph_blocks.blocks = [
            HeadingBlock("Dependency Graph", level=3),
        ]

        for frame_id in target_frames:
            dependency_graph_files = [f for f in self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value) if f.base_name.startswith(f"frame_{frame_id}_dep")]
            dependency_graph_files = sorted(dependency_graph_files, key=lambda x: x.base_name)
            isolated_graph_files = [f for f in self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value) if f.base_name == f"frame_{frame_id}_no_dep.svg"]
            frame_dependency_graph_files = [f for f in self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.ALL_DEP_GRAPHS_LINK.value) if f.base_name == f"cross_frame_{frame_id}_dep.svg"]

            if not (dependency_graph_files or isolated_graph_files or frame_dependency_graph_files):
                continue

            graph_blocks.blocks += [HeadingBlock(f"Frame {frame_id}", level=4)]
            if dependency_graph_files:
                graph_blocks.blocks += [
                    TextBlock(f"Graph {i}", bold=True, paragraph=True) +
                    ImageBlock("/" + os.path.relpath(dep_graph.absolute_path, self.hugo_static_root_path))
                    for i, dep_graph in enumerate(dependency_graph_files)
                ]

            if isolated_graph_files:
                graph_blocks.blocks += [HeadingBlock("Isolated Nodes", level=5)]
                graph_blocks.blocks += [
                    ImageBlock("/" + os.path.relpath(isolated_graph.absolute_path, self.hugo_static_root_path))
                    for isolated_graph in isolated_graph_files
                ]

            if frame_dependency_graph_files:
                graph_blocks.blocks += [HeadingBlock("Frame Dependency", level=4)]
                graph_blocks.blocks += [
                    ImageBlock("/" + os.path.relpath(frame_dep_graph.absolute_path, self.hugo_static_root_path))
                    for frame_dep_graph in frame_dependency_graph_files
                ]

        return graph_blocks

    def _generate_thumbnail_blocks(self):
        if not self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value):
            return EmptyBlock()
        thumbnail_blocks = CompositeBlock([
            HeadingBlock("Renderpass Thumbnail Preview", level=3),
        ])
        # Collect all thumbnail filenames once
        thumbnails = [file.absolute_path for file in self.file_bundle.get_files(CoreAnalyzerHugoFilePattern.THUMBNAILS_LINK.value)]
        target_frames = self.rp_result_data_parser.target_frames
        for frame_id in target_frames:
            # Build a pre-index: api_ordered_pass_id -> [basename, ...] for this frame.
            # This avoids repeated scans of the thumbnail list and makes the node-first
            # lookup O(1) per node.
            pass_id_to_files: dict[int, list[str]] = {}
            for path in thumbnails:
                basename = os.path.basename(path)
                m = re.search(rf"frame_{frame_id}_pass_id_(\d+)", basename)
                if m:
                    pid = int(m.group(1))
                    pass_id_to_files.setdefault(pid, []).append(basename)

            # Iterate rp_graph nodes in topological order and collect only those that
            # have a matching thumbnail.  Nodes without a snapshot are simply skipped,
            # so no entry can ever be labelled "pass_unknown".
            image_files: list[str] = []
            captions: list[str] = []
            links: list[str] = []
            for node in self.rp_result_data_parser.get_nodes(frame_id):
                if node.api_ordered_pass_id is None:
                    continue
                files = pass_id_to_files.get(node.api_ordered_pass_id)
                if not files:
                    continue
                pad_str = self.rp_result_data_parser.get_node_padding_index(frame_id, node.index)
                for fname in sorted(files):
                    image_files.append(fname)
                    captions.append(f"pass_{pad_str}")
                    links.append(f"renderpass/frame_{frame_id}/pass_{pad_str}/")

            if not image_files:
                continue

            thumbnail_blocks.blocks.append(HeadingBlock(LinkBlock(url=f"/renderpass/frame_{frame_id}", text=f"Frame {frame_id}"), level=4))
            thumbnail_blocks.blocks.append(
                GalleryBlock(
                    image_dir=CoreAnalyzerFilePattern.THUMBNAILS.value.flag,
                    image_files=image_files,
                    links=links,
                    captions=captions,
                    layout='row',
                    caption_pattern=r"pass_id_\d+"
                )
            )
            thumbnail_blocks.blocks.append(TextBlock(text="", paragraph=True))

        return thumbnail_blocks
