"""
Resource footprint report generator for Hugo page generation.

Provides ResourceFootprintReportGenerator for generating markdown pages from resource footprint analysis results.
"""
from collections import defaultdict
from typing import DefaultDict, Dict, List, Optional, Set, Tuple
from report_generator.blocks import *
from report_generator.footprint_data import BufferRender, ImageRender, TensorRender
from report_generator.footprint_parser import ResourceFootprintParser
from report_generator.renderpass_parser import RpResultDataParser
from util.basic_utils import logger

class FootprintPaths:
    """Constants for footprint page paths."""

    AS_HANDLE = "/footprint/as_handle"
    AS_GROUP = "/footprint/as_group"
    AS_BUILD = "/footprint/as_build"
    AS_RENDER = "/footprint/as_render"
    BUFFER_HANDLE = "/footprint/buffer_handle"
    BUFFER_RENDER = "/footprint/buffer_render"
    IMAGE_HANDLE = "/footprint/image_handle"
    IMAGE_RENDER = "/footprint/image_render"
    TENSOR_HANDLE = "/footprint/tensor_handle"
    MEMORY_HANDLE = "/footprint/memory_handle"

    @staticmethod
    def anchor(base_path: str, id: str) -> str:
        """Generate anchor link for a given base path and ID."""
        return f"{base_path}/#{ResourceFootprintParser.normalize_resource_id(id)}"


class ResourceFootprintReportGenerator:
    """
    Generates resource footprint report pages for Hugo site from parsed analysis data.

    Attributes:
        resource_footprint_parser (ResourceFootprintParser): Parser for resource footprint data.
        renderpass_parser (RpResultDataParser): Parser for renderpass data.
    """
    def __init__(self, resource_footprint_parser: ResourceFootprintParser, renderpass_parser: RpResultDataParser = None):
        """
        Initializes ResourceFootprintReportGenerator.

        Args:
            resource_footprint_parser (ResourceFootprintParser): Parser for resource footprint data.
            renderpass_parser (RpResultDataParser): Parser for renderpass data.

        Returns:
            None
        """
        self.resource_footprint_parser = resource_footprint_parser
        self.renderpass_parser = renderpass_parser
        self._renderpass_link_cache = None
        self._ambiguous_renderpass_link_warnings: Set[Tuple] = set()

    @property
    def link_maps(self) -> dict:
        """Get link maps with lazy loading and caching."""
        # Parser already has anchor_func set during initialization
        if self.resource_footprint_parser._link_maps_cache is None:
            self.resource_footprint_parser._link_maps_cache = self.resource_footprint_parser.build_link_maps(
                self.resource_footprint_parser._anchor_func or FootprintPaths.anchor
            )
        return self.resource_footprint_parser._link_maps_cache

    def _memory_handle_cell(self, memory_uid) -> 'Block | str':
        if not memory_uid:
            return "N/A"
        if self.resource_footprint_parser.has_memory_handle_data():
            return LinkBlock(url=FootprintPaths.anchor(FootprintPaths.MEMORY_HANDLE, memory_uid), text=memory_uid)
        return memory_uid

    def _resource_handle_cell(self, resource_uid: str) -> Block:
        maps = self.link_maps or {}
        normalized_uid = ResourceFootprintParser.normalize_resource_id(resource_uid)
        for resource_type in ("buffer", "image", "tensor"):
            resource_map = maps.get(resource_type, {})
            url = resource_map.get(resource_uid) or resource_map.get(normalized_uid)
            if url:
                return LinkBlock(url=url, text=resource_uid)
        return TextBlock(resource_uid)

    @staticmethod
    def _tensor_strides_cell(tensor) -> str:
        if tensor.strides:
            return ", ".join(str(s) for s in tensor.strides)
        if tensor.tiling == "VK_TENSOR_TILING_OPTIMAL_ARM":
            return "N/A (optimal tiling: pStrides is NULL)"
        if tensor.tiling == "VK_TENSOR_TILING_LINEAR_ARM":
            return "N/A (linear packed strides are implementation-chosen)"
        return "N/A"

    def _warn_skip_empty_page(self, title: str, path: str, reason: str) -> None:
        logger.warning(f"Resource footprint: skip generating '{title}' ({path}) - {reason}.")

    def _build_renderpass_link_cache(self) -> DefaultDict[Tuple[int, int], List[Tuple[Optional[int], str, int]]]:
        # Maps (frame_id, trigger_gid) -> list of (submission_order, url, pass_id).
        # submission_order is the GLOBAL submit order (rp_graph Submission.order), which equals the
        # footprint render row's submission_id. It is used to disambiguate a gid that recurs across
        # submissions (e.g. a reused secondary command buffer). It is None when the renderpass parser
        # does not expose submission data, in which case we fall back to the legacy single-match logic.
        cache: DefaultDict[Tuple[int, int], List[Tuple[Optional[int], str, int]]] = defaultdict(list)
        if not self.renderpass_parser:
            return cache
        get_node_submission = getattr(self.renderpass_parser, "get_node_submission", None)
        for frame_id, node_index, trigger_gid, same_gid_index in self.renderpass_parser.get_ordered_trigger_gids() or []:
            url = self.renderpass_parser.get_trigger_func_link(frame_id, node_index, trigger_gid, same_gid_index)
            pass_id = self.renderpass_parser.get_node_padding_index(frame_id, node_index)
            submission_order: Optional[int] = None
            if get_node_submission is not None:
                submission = get_node_submission(frame_id, node_index)
                if submission is not None:
                    submission_order = getattr(submission, "order", None)
            cache[(frame_id, trigger_gid)].append((submission_order, url, pass_id))
        return cache

    def _find_renderpass_link(self, frame_index: int, gid: int, submission_id: Optional[int] = None):
        if not self.renderpass_parser:
            return None, None
        if self._renderpass_link_cache is None:
            self._renderpass_link_cache = self._build_renderpass_link_cache()
        key = (frame_index, gid)
        matches = self._renderpass_link_cache.get(key, [])
        if not matches:
            return None, None
        # Disambiguate by submission when both the footprint row and the rp_graph carry submission info.
        if submission_id is not None and any(order is not None for order, _url, _pass in matches):
            filtered = [(url, pass_id) for order, url, pass_id in matches if order == submission_id]
            if len(filtered) == 1:
                return filtered[0]
            warn_key = (frame_index, gid, submission_id)
            if warn_key not in self._ambiguous_renderpass_link_warnings:
                reason = (
                    "no renderpass link in that submission" if not filtered
                    else "multiple renderpass links in that submission"
                )
                logger.warning(
                    f"Resource footprint: cannot resolve renderpass link for frame {frame_index}, "
                    f"gid {gid}, submission {submission_id} ({reason}); leaving footprint text unlinked."
                )
                self._ambiguous_renderpass_link_warnings.add(warn_key)
            return None, None
        # Legacy path: submission disambiguation unavailable (old rp_graph or footprint without submission).
        if len(matches) == 1:
            _order, url, pass_id = matches[0]
            return url, pass_id
        warn_key = (frame_index, gid, None)
        if warn_key not in self._ambiguous_renderpass_link_warnings:
            logger.warning(
                f"Resource footprint: ambiguous renderpass link for frame {frame_index}, gid {gid}; "
                "leaving footprint text unlinked to avoid misnavigation."
            )
            self._ambiguous_renderpass_link_warnings.add(warn_key)
        return None, None

    def generate_as_handle_footprint_page(self, as_group_link_map, as_handle_link_map) -> PageBlock | None:
        """
        Generates AS handle footprint page.

        Args:
            resource_footprint_parser (ResourceFootprintParser): Parser for resource footprint data.
            as_group_link_map (dict): AS group link map.
            as_handle_link_map (dict): AS handle link map.

        Returns:
            PageBlock: AS handle footprint page block.
        """
        title = "AS Handle Footprint"
        path = f"{FootprintPaths.AS_HANDLE}.md"

        if not self.resource_footprint_parser.has_as_handle_data():
            self._warn_skip_empty_page(title, path, "no AS handle footprint data")
            return None

        handles = self.resource_footprint_parser.data.acceleration_structure_footprint.handles

        handle_sections = []
        for handle_id, handle in handles.items():
            table_headers = ["Handle ID", "Group ID", "Type", "Create GID", "Destroy GID"]
            group_link = as_group_link_map.get(handle.as_group_id, str(handle.as_group_id))
            table_rows = [[
                handle_id,
                LinkBlock(url=group_link, text=str(handle.as_group_id)),
                handle.type,
                handle.create_gid,
                handle.destroy_gid,
            ]]
            handle_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(handle_id)))
            handle_sections.append(HeadingBlock(f"{handle_id}", level=2))
            handle_sections.append(
                TableBlock(headers=table_headers, rows=table_rows, vertical=True)
            )
        if not handle_sections:
            self._warn_skip_empty_page(title, path, "no valid AS handle entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=handle_sections)

    def generate_as_group_footprint_page(self, as_group_link_map, as_handle_link_map, as_build_link_map, as_render_link_map, buffer_link_map) -> PageBlock | None:
        """
        Generates AS group footprint page.

        Args:
            as_group_link_map (dict): AS group link map.
            as_handle_link_map (dict): AS handle link map.
            as_build_link_map (dict): Build link map.
            as_render_link_map (dict): Render link map.
            buffer_link_map (dict): Buffer link map.

        Returns:
            PageBlock: AS group footprint page block.
        """
        title = "AS Group Footprint"
        path = f"{FootprintPaths.AS_GROUP}.md"

        if not self.resource_footprint_parser.has_as_group_data():
            self._warn_skip_empty_page(title, path, "no AS group footprint data")
            return None

        as_groups = self.resource_footprint_parser.data.acceleration_structure_footprint.as_groups

        group_sections = []
        for group_id, group in as_groups.items():
            table_headers = ["Group ID", "Buffer Handle", "Device Address", "Offset", "Size", "Builds", "Handles", "Renders"]
            build_links = [
                LinkBlock(url=as_build_link_map.get(b, FootprintPaths.anchor(FootprintPaths.AS_BUILD, b)), text=str(b))
                for b in group.builds
            ]
            builds_cell = CompositeBlock(build_links, delimiter="") if build_links else ""
            handle_links = [
                LinkBlock(url=as_handle_link_map.get(h, FootprintPaths.anchor(FootprintPaths.AS_HANDLE, h)), text=str(h))
                for h in group.handles
            ]
            handles_cell = CompositeBlock(handle_links, delimiter="") if handle_links else ""
            render_links = [
                LinkBlock(url=as_render_link_map.get(r, FootprintPaths.anchor(FootprintPaths.AS_RENDER, r)), text=str(r))
                for r in group.renders
            ]
            renders_cell = CompositeBlock(render_links, delimiter="") if render_links else ""
            
            # Check if buffer handle exists in buffer_footprint and create link if it does
            buf_handle_cell = group.buf_u_hdl
            if group.buf_u_hdl in buffer_link_map:
                buf_handle_cell = LinkBlock(url=buffer_link_map[group.buf_u_hdl], text=str(group.buf_u_hdl))
            
            table_rows = [[
                group_id,
                buf_handle_cell,
                group.device_address,
                group.offset,
                group.size,
                builds_cell,
                handles_cell,
                renders_cell,
            ]]
            group_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(group_id)))
            group_sections.append(HeadingBlock(f"{group_id}", level=2))
            group_sections.append(
                TableBlock(headers=table_headers, rows=table_rows, vertical=True)
            )
        if not group_sections:
            self._warn_skip_empty_page(title, path, "no valid AS group entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=group_sections)

    def generate_as_footprint_pages(self) -> list[PageBlock]:
        """
        Generates all resource footprint pages (AS handle, AS group, build, render).

        Returns:
            list[PageBlock]: List of all resource footprint page blocks.
        """
        # Get cached link maps
        maps = self.link_maps
        pages = [
            self.generate_as_handle_footprint_page(maps['as_group'], maps['as_handle']),
            self.generate_as_group_footprint_page(maps['as_group'], maps['as_handle'], maps['as_build'], maps['as_render'], maps['buffer']),
            self.generate_as_build_footprint_page(maps['as_group'], maps['as_handle']),
            self.generate_as_render_footprint_page(maps['as_group'], maps['as_handle']),
        ]
        return [p for p in pages if p is not None]

    def generate_as_build_footprint_page(self, as_group_link_map, as_handle_link_map) -> PageBlock | None:
        """
        Generates build footprint page.

        Args:
            as_group_link_map (dict): AS group link map.
            as_handle_link_map (dict): AS handle link map.

        Returns:
            PageBlock: Build footprint page block.
        """
        title = "AS Build Footprint"
        path = f"{FootprintPaths.AS_BUILD}.md"

        if not self.resource_footprint_parser.has_as_build_data():
            self._warn_skip_empty_page(title, path, "no AS build footprint data")
            return None

        builds = self.resource_footprint_parser.data.acceleration_structure_footprint.builds

        build_sections = []
        for build_id, build in builds.items():
            table_headers = ["Build ID", "Submission", "AS Group", "AS Type", "AS Handle", "Frame Index", "GID", "Mode", "Primitive Count"]
            as_group_link = as_group_link_map.get(build.as_group, str(build.as_group))
            as_handle_link = as_handle_link_map.get(build.as_u_hdl, str(build.as_u_hdl))
            table_rows = [[
                build_id,
                f"Submit_{build.submission_id}",
                LinkBlock(url=as_group_link, text=str(build.as_group)),
                build.as_type,
                LinkBlock(url=as_handle_link, text=str(build.as_u_hdl)),
                build.frame_index,
                build.gid,
                build.mode,
                build.primitive_count,
            ]]
            build_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(build_id)))
            build_sections.append(HeadingBlock(f"{build_id}", level=2))
            build_sections.append(TableBlock(headers=table_headers, rows=table_rows, vertical=True))
        if not build_sections:
            self._warn_skip_empty_page(title, path, "no valid AS build entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=build_sections)

    def generate_as_render_footprint_page(self, as_group_link_map, as_handle_link_map) -> PageBlock | None:
        """
        Generates render footprint page.

        Args:
            as_group_link_map (dict): AS group link map.
            as_handle_link_map (dict): AS handle link map.

        Returns:
            PageBlock: Render footprint page block.
        """
        title = "AS Render Footprint"
        path = f"{FootprintPaths.AS_RENDER}.md"

        if not self.resource_footprint_parser.has_as_render_data():
            self._warn_skip_empty_page(title, path, "no AS render footprint data")
            return None

        renders = self.resource_footprint_parser.data.acceleration_structure_footprint.renders

        render_sections = []
        for render_id, render in renders.items():
            table_headers = ["Render ID", "Submission", "AS Group", "Handle", "GID", "Frame Index", "Render Type"]
            as_group_link = as_group_link_map.get(render.as_group_id, str(render.as_group_id))
            handle_link = as_handle_link_map.get(render.as_u_hdl, str(render.as_u_hdl))
            table_rows = [[
                render_id,
                f"Submit_{render.submission_id}",
                LinkBlock(url=as_group_link, text=str(render.as_group_id)),
                LinkBlock(url=handle_link, text=str(render.as_u_hdl)),
                render.gid,
                render.frame_index,
                render.render_type,
            ]]
            render_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(render_id)))
            render_sections.append(HeadingBlock(f"{render_id}", level=2))
            render_sections.append(TableBlock(headers=table_headers, rows=table_rows, vertical=True))
        if not render_sections:
            self._warn_skip_empty_page(title, path, "no valid AS render entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=render_sections)

    def generate_resource_footprint_pages(self) -> list[PageBlock]:
        """
        Generates all resource footprint pages (AS handle, AS group, build, render, buffer, image) by calling generate_as_footprint_pages, generate_buffer_footprint_pages, and generate_image_footprint_pages.

        Returns:
            list[PageBlock]: List of all resource footprint page blocks.
        """
        resource_footprint_pages = []

        # Add an index page under /footprint that links to child footprint pages
        index_page = self.generate_footprint_index_page()
        if index_page:
            resource_footprint_pages.append(index_page)

        resource_footprint_pages.extend(self.generate_as_footprint_pages())
        resource_footprint_pages.extend(self.generate_buffer_footprint_pages())
        resource_footprint_pages.extend(self.generate_image_footprint_pages())
        resource_footprint_pages.extend(self.generate_tensor_footprint_pages())
        resource_footprint_pages.extend(self.generate_memory_footprint_pages())

        return resource_footprint_pages

    def generate_footprint_index_page(self) -> PageBlock | None:
        """
        Generates a footprint index page that provides cards linking to available
        child footprint pages (Buffer, Image, AS groups etc.). This ensures the
        top-level /footprint page contains navigable links instead of being empty.

        Returns:
            PageBlock: Index page block, or None if no child pages exist.
        """
        title = "Resource Footprint"
        path = "/footprint/_index.md"

        # Build cards for pages that exist using parser availability checks
        cards = []

        # Buffer footprint
        if self.resource_footprint_parser.has_buffer_handle_data():
            buf_seg = FootprintPaths.BUFFER_HANDLE.rsplit('/', 1)[-1] + '/'
            cards.append(CardBlock(
                link=buf_seg,
                title="Buffer Footprint",
                subtitle="Inspect buffer handles and render footprints",
            ))

        # Image footprint
        if self.resource_footprint_parser.has_image_handle_data():
            img_seg = FootprintPaths.IMAGE_HANDLE.rsplit('/', 1)[-1] + '/'
            cards.append(CardBlock(
                link=img_seg,
                title="Image Footprint",
                subtitle="Inspect image handles and render footprints",
            ))

        # AS footprint (any AS-related data)
        if (
            self.resource_footprint_parser.has_as_group_data()
            or self.resource_footprint_parser.has_as_handle_data()
            or self.resource_footprint_parser.has_as_build_data()
            or self.resource_footprint_parser.has_as_render_data()
        ):
            as_seg = FootprintPaths.AS_GROUP.rsplit('/', 1)[-1] + '/'
            cards.append(CardBlock(
                link=as_seg,
                title="AS Footprint",
                subtitle="Acceleration Structure handles, groups, builds and renders",
            ))

        # Tensor footprint (VK_ARM_tensors)
        if self.resource_footprint_parser.has_tensor_handle_data():
            tensor_seg = FootprintPaths.TENSOR_HANDLE.rsplit('/', 1)[-1] + '/'
            cards.append(CardBlock(
                link=tensor_seg,
                title="Tensor Footprint",
                subtitle="Tensor handles and dispatch render footprints (VK_ARM_tensors)",
            ))

        # Memory handle footprint (VkDeviceMemory — Lepus L9+)
        if self.resource_footprint_parser.has_memory_handle_data():
            mem_seg = FootprintPaths.MEMORY_HANDLE.rsplit('/', 1)[-1] + '/'
            cards.append(CardBlock(
                link=mem_seg,
                title="Memory Footprint",
                subtitle="VkDeviceMemory handles and bound resource layout",
            ))

        if not cards:
            # Nothing to link to; skip creating the index page
            return None

        cards_block = CardsBlock(cards=cards, cols=2)

        return PageBlock(title=title, path=path, content_blocks=[cards_block])

    def generate_buffer_handle_footprint_page(self, buffer_as_render_link_map) -> PageBlock | None:
        """
        Generates buffer handle footprint page.

        Args:
            buffer_as_render_link_map (dict): Buffer render link map.

        Returns:
            PageBlock: Buffer handle footprint page block.
        """
        title = "Buffer Handle Footprint"
        path = f"{FootprintPaths.BUFFER_HANDLE}.md"

        if not self.resource_footprint_parser.has_buffer_handle_data():
            self._warn_skip_empty_page(title, path, "no buffer footprint data")
            return None

        buffers = self.resource_footprint_parser.data.buffer_footprint.buffers

        buffer_sections = []
        for buffer_id, buffer in buffers.items():
            if not buffer:
                continue
            
            # Format basic info with safe access
            basic_info = "N/A"
            if buffer.create_info:
                basic_info = f"Size: {buffer.create_info.size}\nUsage: {buffer.create_info.usage}\nSharing: {buffer.create_info.sharing_mode}"
            
            # Format memory requirements with safe access
            mem_req = "N/A"
            if buffer.memory_requirements:
                mem_req = f"Size: {buffer.memory_requirements.size}\nAlignment: {buffer.memory_requirements.alignment}\nType Bits: {buffer.memory_requirements.memory_type_bits}"
            
            # Format AS groups as links to AS group pages
            as_group_map = self.link_maps.get('as_group', {}) if self.link_maps else {}
            if buffer.as_groups:
                ag_links = []
                for gid in buffer.as_groups:
                    gid_str = str(gid)
                    url = as_group_map.get(gid_str, FootprintPaths.anchor(FootprintPaths.AS_GROUP, gid_str))
                    ag_links.append(LinkBlock(url=url, text=gid_str))
                as_groups_cell = CompositeBlock(ag_links)
            else:
                as_groups_cell = "None"
            
            # Create render footprint links
            render_links: List[Block] = []
            for fp_idx, render_id in enumerate(buffer.renders or []):
                render = self.resource_footprint_parser.get_buffer_render(render_id)
                if not render:
                    continue
                url, pass_id = self._find_renderpass_link(render.frame_index, render.gid, render.submission_id)
                link_text = ResourceFootprintParser.format_render_link_text(
                    fp_idx,
                    render.render_type,
                    render.submission_id,
                    render.frame_index,
                    render.gid,
                    pass_id,
                    render.access_mode,
                    render.offset,
                    render.size,
                )
                render_links.append(LinkBlock(url=url, text=link_text) if url else TextBlock(link_text))

            renders_cell = CompositeBlock(render_links, delimiter="") if render_links else "None"
            
            table_headers = ["Handle ID", "AS Groups", "Basic Info", "Bound Memory", "Memory Requirements", "Render Footprint"]
            table_rows = [[
                buffer_id,
                as_groups_cell,
                basic_info,
                self._memory_handle_cell(buffer.bound_memory),
                mem_req,
                renders_cell,
            ]]
            
            buffer_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(buffer_id)))
            buffer_sections.append(HeadingBlock(f"{buffer_id}", level=2))
            buffer_sections.append(TableBlock(headers=table_headers, rows=table_rows, vertical=True))
        
        if not buffer_sections:
            self._warn_skip_empty_page(title, path, "no valid buffer entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=buffer_sections)

    def generate_buffer_footprint_pages(self) -> list[PageBlock]:
        """
        Generates all buffer footprint pages (buffer handle, buffer render).

        Returns:
            list[PageBlock]: List of buffer footprint page blocks.
        """
        # Get cached link maps
        maps = self.link_maps
        buffer_handle_page = self.generate_buffer_handle_footprint_page(maps['buffer_render'])
        return [p for p in [buffer_handle_page] if p is not None]

    def generate_image_handle_footprint_page(self, image_render_link_map) -> PageBlock | None:
        """
        Generates image handle footprint page.

        Args:
            image_render_link_map (dict): Image render link map.

        Returns:
            PageBlock: Image handle footprint page block.
        """
        title = "Image Handle Footprint"
        path = f"{FootprintPaths.IMAGE_HANDLE}.md"

        if not self.resource_footprint_parser.has_image_handle_data():
            self._warn_skip_empty_page(title, path, "no image footprint data")
            return None

        # image_render_link_map is currently unused because we link to renderpass pages
        # (trigger func / pass) instead of a dedicated image_render footprint page.
        images = self.resource_footprint_parser.data.image_footprint.images

        image_sections = []
        for image_id, image in images.items():
            if not image:
                continue
            
            # Format image create info with safe access
            create_info = image.create_info
            extent_str = f"{create_info.extent.width}x{create_info.extent.height}x{create_info.extent.depth}"
            
            # Format memory requirements with safe access
            mem_req = "N/A"
            if image.memory_requirements:
                mem_req = f"Size: {image.memory_requirements.size}\nAlignment: {image.memory_requirements.alignment}\nType Bits: {image.memory_requirements.memory_type_bits}"
            
            # Create render footprint links
            render_links: List[Block] = []
            for fp_idx, render_id in enumerate(image.renders or []):
                render = self.resource_footprint_parser.get_image_render(render_id)
                if not render:
                    continue
                url, pass_id = self._find_renderpass_link(render.frame_index, render.gid, render.submission_id)
                link_text = ResourceFootprintParser.format_render_link_text(
                    fp_idx,
                    render.render_type,
                    render.submission_id,
                    render.frame_index,
                    render.gid,
                    pass_id,
                    render.access_mode,
                    render.mip_level,
                    render.array_layer,
                    param_labels=("Mip", "Layer"),
                )
                render_links.append(LinkBlock(url=url, text=link_text) if url else TextBlock(link_text))

            renders_cell = CompositeBlock(render_links, delimiter="") if render_links else "None"
            
            table_headers = ["Handle ID", "Format", "Extent", "Usage", "Mip Levels", "Array Layers", "Samples", "Bound Memory", "Memory Requirements", "Render Footprint"]
            table_rows = [[
                image_id,
                create_info.format,
                extent_str,
                create_info.usage,
                create_info.mip_levels,
                create_info.array_layers,
                create_info.samples,
                self._memory_handle_cell(image.bound_memory),
                mem_req,
                renders_cell,
            ]]
            
            image_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(image_id)))
            image_sections.append(HeadingBlock(f"{image_id}", level=2))
            image_sections.append(TableBlock(headers=table_headers, rows=table_rows, vertical=True))
        
        if not image_sections:
            self._warn_skip_empty_page(title, path, "no valid image entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=image_sections)

    def generate_image_footprint_pages(self) -> list[PageBlock]:
        """
        Generates all image footprint pages (image handle).

        Returns:
            list[PageBlock]: List of image footprint page blocks.
        """
        # Get cached link maps
        maps = self.link_maps
        image_handle_page = self.generate_image_handle_footprint_page(maps['image_render'])
        return [p for p in [image_handle_page] if p is not None]

    @staticmethod
    def _format_tensor_render_link_text(fp_idx: int, render: TensorRender, pass_id: int = None) -> str:
        """Format render link text for a tensor render entry."""
        render_type_str = ResourceFootprintParser.format_render_type(render.render_type)
        pass_str = f"_Pass_{pass_id}" if pass_id is not None else ""
        access_str = render.access_mode.capitalize()
        submit_str = f"Submit_{render.submission_id}_" if render.submission_id is not None else ""
        return f"FP{fp_idx}: {submit_str}{render_type_str}_GID_{render.gid}_Frame_{render.frame_index}{pass_str}_{access_str}_{render.tensor_uid}"

    def generate_tensor_handle_footprint_page(self) -> 'PageBlock | None':
        """
        Generates tensor handle footprint page.

        Returns:
            PageBlock: Tensor handle footprint page block, or None if no tensor data.
        """
        title = "Tensor Handle Footprint"
        path = f"{FootprintPaths.TENSOR_HANDLE}.md"

        if not self.resource_footprint_parser.has_tensor_handle_data():
            self._warn_skip_empty_page(title, path, "no tensor footprint data")
            return None

        tensors = self.resource_footprint_parser.data.tensor_footprint.tensors
        tensor_sections = []

        for tensor_id, tensor in tensors.items():
            if not tensor:
                continue

            render_links: List[Block] = []
            for fp_idx, render_id in enumerate(tensor.renders or []):
                render = self.resource_footprint_parser.get_tensor_render(render_id)
                if not render:
                    continue
                url, pass_id = self._find_renderpass_link(render.frame_index, render.gid, render.submission_id)
                link_text = self._format_tensor_render_link_text(fp_idx, render, pass_id)
                render_links.append(LinkBlock(url=url, text=link_text) if url else TextBlock(link_text))

            renders_cell = CompositeBlock(render_links, delimiter="") if render_links else "None"

            # Bound memory cell — links to memory handle page when available
            bound_memory_cell: 'Block | str' = self._memory_handle_cell(tensor.bound_memory)

            # Memory requirements cell
            mem_req_cell = "N/A"
            if tensor.memory_requirements:
                r = tensor.memory_requirements
                mem_req_cell = (f"Size: {r.size}\n"
                                f"Alignment: {r.alignment}\n"
                                f"Type Bits: {r.memory_type_bits}")

            # Alias resources cell — links to buffer/image/tensor handle pages when available
            alias_cell: 'Block | str' = "N/A"
            if tensor.alias_resources:
                alias_links = []
                for alias_uid in tensor.alias_resources:
                    alias_links.append(self._resource_handle_cell(alias_uid))
                alias_cell = CompositeBlock(alias_links, delimiter="\n")

            # Dimensions / Strides / Tiling / Usage cells
            dimensions_cell = " × ".join(str(d) for d in tensor.dimensions) if tensor.dimensions else "N/A"
            strides_cell = self._tensor_strides_cell(tensor)
            tiling_cell = tensor.tiling if tensor.tiling else "N/A"
            usage_cell = tensor.usage if tensor.usage else "N/A"

            table_headers = ["Handle ID", "Format", "Dimension Count", "Dimensions", "Strides",
                             "Tiling", "Usage", "Size (bytes)",
                             "Bound Memory", "Memory Requirements", "Create GID", "Destroy GID",
                             "Alias Resources", "Render Footprint"]
            table_rows = [[
                tensor_id,
                tensor.format,
                tensor.dimension_count,
                dimensions_cell,
                strides_cell,
                tiling_cell,
                usage_cell,
                tensor.size,
                bound_memory_cell,
                mem_req_cell,
                tensor.create_gid if tensor.create_gid is not None else "N/A",
                tensor.destroy_gid if tensor.destroy_gid is not None else "N/A",
                alias_cell,
                renders_cell,
            ]]

            tensor_sections.append(AnchorBlock(anchor_id=ResourceFootprintParser.normalize_resource_id(tensor_id)))
            tensor_sections.append(HeadingBlock(f"{tensor_id}", level=2))
            tensor_sections.append(TableBlock(headers=table_headers, rows=table_rows, vertical=True))

        if not tensor_sections:
            self._warn_skip_empty_page(title, path, "no valid tensor entries")
            return None

        return PageBlock(title=title, path=path, content_blocks=tensor_sections)

    def generate_tensor_footprint_pages(self) -> list['PageBlock']:
        """
        Generates all tensor footprint pages (tensor handle).

        Returns:
            list[PageBlock]: List of tensor footprint page blocks.
        """
        tensor_handle_page = self.generate_tensor_handle_footprint_page()
        return [p for p in [tensor_handle_page] if p is not None]

    def generate_memory_handle_footprint_page(self) -> 'PageBlock | None':
        """
        Generates a single aggregate memory handle page (like buffer_handle.md).
        Each memory handle gets an AnchorBlock so that FootprintPaths.anchor(MEMORY_HANDLE, uid)
        links from tensor/buffer/image pages work correctly.
        """
        if not self.resource_footprint_parser.has_memory_handle_data():
            return None

        path = f"{FootprintPaths.MEMORY_HANDLE}.md"
        all_sections = []

        for handle in self.resource_footprint_parser.data.memory_footprint.handles:
            uid_norm = ResourceFootprintParser.normalize_resource_id(handle.uid)
            all_sections.append(AnchorBlock(anchor_id=uid_norm))
            all_sections.append(HeadingBlock(f"Memory Handle {handle.uid}", level=2))
            all_sections.append(TableBlock(
                headers=["Field", "Value"],
                rows=[["Allocate Size", f"{handle.allocate_size:,} bytes"]],
                vertical=False,
            ))
            all_sections.append(HeadingBlock("Bound Resources", level=3))

            sorted_resources = sorted(handle.bound_resources, key=lambda r: (r.offset, r.uid))
            resource_rows = []
            for res in sorted_resources:
                rn = ResourceFootprintParser.normalize_resource_id(res.uid)
                if res.resource_type == "tensor":
                    link_url = FootprintPaths.anchor(FootprintPaths.TENSOR_HANDLE, rn)
                elif res.resource_type == "buffer":
                    link_url = FootprintPaths.anchor(FootprintPaths.BUFFER_HANDLE, rn)
                elif res.resource_type == "image":
                    link_url = FootprintPaths.anchor(FootprintPaths.IMAGE_HANDLE, rn)
                else:
                    link_url = None
                uid_cell = LinkBlock(url=link_url, text=res.uid) if link_url else res.uid
                resource_rows.append([res.offset, res.size, uid_cell, res.resource_type])

            all_sections.append(TableBlock(
                headers=["Offset", "Size", "UID", "Type"],
                rows=resource_rows,
                vertical=False,
            ))

        return PageBlock(title="Memory Handle Footprint", path=path, content_blocks=all_sections)

    def generate_memory_footprint_pages(self) -> list['PageBlock']:
        """
        Generates all memory handle footprint pages.

        Returns:
            list[PageBlock]: List of memory footprint page blocks.
        """
        memory_handle_page = self.generate_memory_handle_footprint_page()
        return [p for p in [memory_handle_page] if p is not None]
