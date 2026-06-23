import os
import time
from typing import List
from plugin.memory_profiler import *
from report_generator.blocks import *
from report_generator.footprint_parser import ResourceFootprintParser
from report_generator.home_parser import HomeDataParser
from report_generator.renderpass_data import Frame
from report_generator.renderpass_parser import RpResultDataParser
from report_generator.barrier_filter import FilteredValidationResult

BLOCK_REGISTRY = {
    "TextBlock": TextBlock,
    "LinkBlock": LinkBlock,
    "HeadingBlock": HeadingBlock,
    "ListBlock": ListBlock,
    "TableBlock": TableBlock,
    "CardBlock": CardBlock,
    "CardsBlock": CardsBlock,
    "CompositeBlock": CompositeBlock,
    "EmptyBlock": EmptyBlock,
}

class DataDrivenHomePageGenerator:
    """Generic materializer of evaluated BlockSpec to Block trees."""

    def __init__(self, parser: HomeDataParser):
        self.parser = parser

    def _materialize(self, spec_or_value):
        if spec_or_value is None:
            return None

        if isinstance(spec_or_value, Block):
            return spec_or_value

        if isinstance(spec_or_value, dict) and "type" in spec_or_value:
            t = spec_or_value["type"]
            args = spec_or_value.get("args", {}) or {}
            ctor = BLOCK_REGISTRY.get(t)
            if not ctor:
                return EmptyBlock()

            mat_args = {}
            for k, v in args.items():
                if t == "TableBlock" and k == "rows" and isinstance(v, list):
                    mat_args[k] = [
                        [self._materialize(cell) for cell in row]
                        for row in v
                    ]
                elif isinstance(v, list):
                    mat_args[k] = [self._materialize(item) for item in v]
                else:
                    mat_args[k] = self._materialize(v)

            return ctor(**mat_args)

        if isinstance(spec_or_value, list):
            return [self._materialize(x) for x in spec_or_value]

        return spec_or_value

    def generate_home_page(self):
        home_data = self.parser.get_home_data()
        blocks = []

        # Render each section in insertion order
        for section_name, specs in home_data.items():
            mat = self._materialize(specs)
            blocks.append(CompositeBlock(blocks=mat) if isinstance(mat, list) else mat)
        
        if self.parser.profile == "service":
            rp_graph_data_parser = self.parser.result_packets[0].rp_graph_data_parser
            footprint_parser = self.parser.result_packets[0].footprint_parser
            if rp_graph_data_parser and rp_graph_data_parser.issue_detector_parser.has_issue:
                issue_overview_block = self._generate_issue_overview(rp_graph_data_parser, footprint_parser)
                blocks.append(issue_overview_block)

        return PageBlock(
            title="Home",
            path="/_index.md",
            content_blocks=blocks,
            metadata={"toc": True},
        )

    def _generate_warning_storage_block(self, frame_data: Frame, rp_result_data_parser: RpResultDataParser, footprint_parser: ResourceFootprintParser) -> Block:
        """
        Returns a table block showing which warning storage images are used in which passes for a frame.
        """
        issue_detector_parser = rp_result_data_parser.issue_detector_parser
        warning_img_map = issue_detector_parser.get_frame_warning_image_pass_map(frame_data)
        if not warning_img_map:
            return None
        # Build table data
        head = ["Warning Storage Images", "Used in Pass"]
        data = []
        for img, passes in warning_img_map.items():
            pass_links = CompositeBlock([
                LinkBlock(
                    url=f"/renderpass/frame_{frame_data.id}/pass_{rp_result_data_parser.get_node_padding_index(frame_data.id, pass_id)}/",
                    text=f"Pass {rp_result_data_parser.get_node_padding_index(frame_data.id, pass_id)}", inline=True
                )
                for pass_id in passes
            ], delimiter=", ")
            img_uid_block = TextBlock(img)
            if footprint_parser and footprint_parser.get_image_link(img):
                img_uid_block = LinkBlock(
                    url=footprint_parser.get_image_link(img),
                    text=img,
                    inline=True
                )
            data.append(
                [img_uid_block, pass_links]
            )

        return TableBlock(headers=head, rows=data)
    
    def _build_validation_row(
        self,
        filtered_result: FilteredValidationResult,
        rp_result_data_parser: RpResultDataParser,
        footprint_parser: ResourceFootprintParser,
        include_filter_reason: bool = False
    ) -> List[Block]:
        """
        Build a single table row for a validation result.
        
        Args:
            filtered_result (FilteredValidationResult): The filtered validation result.
            rp_result_data_parser (RpResultDataParser): Parser for renderpass data.
            footprint_parser (ResourceFootprintParser): Parser for footprint data.
            include_filter_reason (bool): Whether to include filter reason column.
            
        Returns:
            List[Block]: Table row cells.
        """
        edge = filtered_result.edge
        val = filtered_result.validation_result
        
        src_cell = TextBlock(f"F{edge.src_frame}:Pass{edge.src_node}")
        dst_cell = TextBlock(f"F{edge.dst_frame}:Pass{edge.dst_node}")
        resource_cell = TextBlock(edge.resource)
        
        if edge.src_frame in rp_result_data_parser.target_frames:
            src_cell = LinkBlock(
                url=f"/renderpass/frame_{edge.src_frame}/pass_{rp_result_data_parser.get_node_padding_index(edge.src_frame, edge.src_node)}/",
                text=src_cell.text,
                inline=True
            )
        if edge.dst_frame in rp_result_data_parser.target_frames:
            dst_cell = LinkBlock(
                url=f"/renderpass/frame_{edge.dst_frame}/pass_{rp_result_data_parser.get_node_padding_index(edge.dst_frame, edge.dst_node)}/",
                text=dst_cell.text,
                inline=True
            )

        res_link = None
        if footprint_parser:
            res_link = footprint_parser.get_image_link(edge.resource) or footprint_parser.get_buffer_link(edge.resource) or footprint_parser.get_tensor_link(edge.resource) or footprint_parser.get_as_link(edge.resource)
            if res_link:
                resource_cell = LinkBlock(
                    url=res_link,
                    text=edge.resource,
                    inline=True
                )

        row = [
            CompositeBlock([src_cell, TextBlock(" -> "), dst_cell], delimiter=""),
            resource_cell,
            TextBlock(rp_result_data_parser.resource_type_map.get(edge.resource, "Unknown").replace("_", " ").capitalize()),
            TextBlock(val.reason or "Unknown")
        ]
        
        if include_filter_reason:
            row.append(TextBlock(filtered_result.filter_reason or ""))
        
        return row
    
    def _generate_sync_validation_block(
        self,
        frame_data: Frame,
        rp_result_data_parser: RpResultDataParser,
        footprint_parser: ResourceFootprintParser
    ) -> Block:
        """
        Returns a composite block showing synchronization validation issues for a frame.
        
        Generates two tables:
        1. Fence / Pipeline Barrier Issues - issues that passed through the filter
        2. Pipeline Barrier Issues (Likely False Positives) - issues filtered with reasons
        """
        issue_detector_parser = rp_result_data_parser.issue_detector_parser
        # Get filtered results
        confirmed, filtered = issue_detector_parser.get_filtered_validation_results(frame_data)
        
        if not confirmed and not filtered:
            return None
        
        result = EmptyBlock()
        
        # Fence / Pipeline Barrier Issues table
        if confirmed:
            confirmed_head = ["Dependency Scope", "Affected Resource", "Resource Type", "Issue Description"]
            confirmed_data = [
                self._build_validation_row(r, rp_result_data_parser, footprint_parser, include_filter_reason=False)
                for r in confirmed
            ]
            result += HeadingBlock("Fence / Pipeline Barrier Issues", level=5)
            result += TextBlock(
                "These issues are identified based on pipeline barriers and fences. When reviewing them, check if other sync primitives (semaphores, events) or Vulkan implicit mechanisms already resolve the hazard. Lepus does not yet track semaphores, events, or implicit sync, so extra care is required.",
                paragraph=True
            )
            result += TableBlock(headers=confirmed_head, rows=confirmed_data)
        
        # Pipeline Barrier Issues (Likely False Positives) table
        if filtered:
            filtered_head = ["Dependency Scope", "Affected Resource", "Resource Type", "Issue Description"]
            filtered_data = [
                self._build_validation_row(r, rp_result_data_parser, footprint_parser, include_filter_reason=False)
                for r in filtered
            ]
            result += HeadingBlock("Pipeline Barrier Issues (Likely False Positives)", level=5)
            result += TextBlock(
                "These reports indicate missing barriers between color attachments and later passes, or between buffer read/write operations according to Vulkan API usages, while in real content our runtime results show no visible quality issues from their absence. This may suggest that device vendors handle synchronization internally at the hardware level.",
                paragraph=True
            )
            result += TableBlock(headers=filtered_head, rows=filtered_data)
        
        return result

    def _generate_empty_pass_block(self, frame_data: Frame, rp_result_data_parser: RpResultDataParser) -> Block:
        issue_detector_parser = rp_result_data_parser.issue_detector_parser
        empty_pass_nodes = getattr(issue_detector_parser, "empty_pass_nodes", None)
        if not empty_pass_nodes:
            return None

        rows = []
        for node_idx, info in empty_pass_nodes.items():
            node = rp_result_data_parser.get_node(frame_data.id, node_idx)
            if node is None:
                continue
            is_empty = info.get("is_empty", False) if isinstance(info, dict) else bool(info)
            reasons = info.get("reasons", []) if isinstance(info, dict) else []
            if not is_empty:
                continue

            pass_id = rp_result_data_parser.get_node_padding_index(frame_data.id, node_idx)
            pass_link = LinkBlock(
                url=f"/renderpass/frame_{frame_data.id}/pass_{pass_id}/",
                text=f"Pass {pass_id}",
                inline=True
            )
            reason_text = "\n".join(reasons) if reasons else "Marked as empty pass."
            rows.append([pass_link, TextBlock(reason_text, paragraph=True)])

        if not rows:
            return None
        return TableBlock(headers=["Pass", "Reasons"], rows=rows)

    def _generate_clear_store_block(self, frame_data: Frame, rp_result_data_parser: RpResultDataParser) -> Block:
        issue_detector_parser = rp_result_data_parser.issue_detector_parser
        clear_store_nodes = getattr(issue_detector_parser, "clear_store_pass_nodes", None)
        if not clear_store_nodes:
            return None

        rows = []
        for node_idx, infos in clear_store_nodes.items():
            node = rp_result_data_parser.get_node(frame_data.id, node_idx)
            if node is None or not infos:
                continue
            pass_id = rp_result_data_parser.get_node_padding_index(frame_data.id, node_idx)
            pass_link = LinkBlock(
                url=f"/renderpass/frame_{frame_data.id}/pass_{pass_id}/",
                text=f"Pass {pass_id}",
                inline=True
            )
            for info in infos:
                attachment = info.get("attachment_uid", "-")
                hint = info.get("optimize_hint", "") or "Optimization suggested."
                rows.append([
                    pass_link,
                    TextBlock(str(attachment), paragraph=True),
                    TextBlock(hint, paragraph=True)
                ])

        if not rows:
            return None
        return TableBlock(headers=["Pass", "Attachment", "Hint"], rows=rows)

    def _generate_issue_overview(self, rp_result_data_parser : RpResultDataParser, footprint_parser : ResourceFootprintParser) -> Block:
        """
        Returns a report block summarizing all warning storage images and their usage per frame.
        """
        issue_detector_parser = rp_result_data_parser.issue_detector_parser
        if not issue_detector_parser.has_issue:
            return EmptyBlock()
        report = HeadingBlock(TextBlock("Issue Detector"), level=2)
        for device_item in rp_result_data_parser.data.devices.values():
            warning_imgs = device_item.warning_storage_images
            if warning_imgs:
                report += HeadingBlock("Warning Storage Images", level=3)
                report += TextBlock(
                    "Warning Storage Images are images allocated with the `VK_IMAGE_USAGE_STORAGE_BIT` flag "
                    "whose output is never written back by a shader (i.e. the shader reads but does not store to them).",
                    paragraph=True
                )
                for frame_data in device_item.frames:
                    block = self._generate_warning_storage_block(frame_data, rp_result_data_parser, footprint_parser)
                    if block is not None:
                        report += HeadingBlock(f"Frame {frame_data.id}", level=4) + block

            if rp_result_data_parser.issue_detector_parser.has_barrier_validation:
                report += HeadingBlock("Synchronization Issues", level=3)
                for frame_data in device_item.frames:
                    block = self._generate_sync_validation_block(frame_data, rp_result_data_parser, footprint_parser)
                    if block is not None:
                        report += HeadingBlock(f"Frame {frame_data.id}", level=4) + block

            # Optional AI detectors
            for frame_data in device_item.frames:
                empty_block = self._generate_empty_pass_block(frame_data, rp_result_data_parser)
                if empty_block is not None:
                    report += HeadingBlock("Empty Passes", level=3)
                    report += HeadingBlock(f"Frame {frame_data.id}", level=4) + empty_block

                clear_store_block = self._generate_clear_store_block(frame_data, rp_result_data_parser)
                if clear_store_block is not None:
                    report += HeadingBlock("Renderpass LoadOp / StoreOp Optimization Recommendations", level=3)
                    report += HeadingBlock(f"Frame {frame_data.id}", level=4) + clear_store_block

        return report
