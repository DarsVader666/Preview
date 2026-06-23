import html
import math
import os
import re
import subprocess
from enum import Enum
from graphviz import Digraph
import matplotlib
import networkx as nx
import matplotlib.pyplot as plt
from xml.etree import ElementTree as ET
from typing import Optional, Set, Tuple, List, Dict, Any
from matplotlib.ticker import FuncFormatter
from dataclasses import dataclass, field
from file_ops.file_generator import *
from file_ops.file_bundle import *
from report_generator.renderpass_data import Edge, Frame, Node, RpResultData, get_resource_type
from report_generator.renderpass_data import parse_json_to_dataclass
from report_generator.barrier_filter import BarrierValidationFilter

GRAPHVIZ_RENDER_ATTEMPTS: Tuple[Tuple[str, int], ...] = (
    ("dot", 60),
    ("sfdp", 20),
    ("neato", 20),
)


class ValidationState(Enum):
    """Validation state for edge barrier synchronization."""
    VALID = "valid"                              # ⚫ Black edge, no symbol
    INVALID = "invalid"                          # 🔴 Red edge, ⚠ symbol  
    FILTERED_FALSE_POSITIVE = "filtered"         # 🟡 Yellow edge, no symbol (likely false positive)


@dataclass
class ProcessedEdge:
    """
    Wraps an Edge and adds analysis fields for graph processing.
    Access to Edge fields is transparent via __getattr__.
    """
    edge: Edge
    # Add analysis fields
    src_type: str = ""
    dst_type: str = ""
    validation_state: ValidationState = field(default=ValidationState.VALID)

    def __getattr__(self, name):
        # Transparent access to Edge attributes
        return getattr(self.edge, name)

class FlagInfo:
    """
    Stores flag information for renderpass nodes.

    Attributes:
        DEFAULT_COLOR (str): Default color for unknown flags.
        DEFAULT_FLAG (str): Default flag name.
        FLAG_INFO (Dict[str, Tuple[str, str]]): Mapping of flag to (name, color).
    """
    DEFAULT_COLOR = "#D3D3D3"
    DEFAULT_FLAG = "Unknown"
    FLAG_INFO: Dict[str, Tuple[str, str]] = {
        "graphics_pipeline": ("GraphicsPass", "#FFC0CB"),
        "compute_pipeline": ("ComputePass", "#ADD8E6"),
        "ray_tracing_pipeline": ("RayTracingPipeline", "#20B2AA"),
        "data_graph_dispatch": ("DataGraph", "#C8A2C8"),
        "transfer_buffer": ("TransferBuffer", "#D9DCD6"),
        "device_build_as": ("DeviceBuildAs", "#FFDAB9"),
        "secondary_command_buffer": ("SecondaryCmdBuf", "#7C93C3"),
        "transfer_image": ("TransferImage", "#90EE90"),
        "fill": ("Fill", "#A8C686"),
        "ray_query": ("RayQuery", "#A8C686"),
        "buffer_ref": ("BufferRef", "#90EE90"),
        "host_copy_as": ("HostCopyAs", "#7C93C3"),
        "device_copy_as": ("DeviceCopyAs", "#FFDAB9"),
        "resolve": ("Resolve", "#D9DCD6"),
        "clear": ("Clear", "#20B2AA"),
        "host_build_as": ("HostBuildAs", "#ADD8E6"),

        "host_write": ("HostWrite", "#F7D38E"),
        "host_sync": ("HostSync", "#B7AAD0"),
        "barrier": ("Barrier", "#D1B2B2"),
        "queue_submission": ("QueueSubmission", "#788CA4"),

        # TODO: The two keys are not part of the flag, may be moved to other place
        "frame": ("Frame", "#E11223"),
        "cross_frame": ("CrossFramePass", "#FFFFE0"),
    }

    @classmethod
    def get_flag_info(cls, flag: str) -> Tuple[str, str]:
        return cls.FLAG_INFO.get(flag, (cls.DEFAULT_FLAG, cls.DEFAULT_COLOR))
    
class MemoryProfilerGraphGenerator(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, output_format : str = "svg"):
        super().__init__(src_bundle, 
                         [MemoryProfilerFilePattern.MEMORY_HEAP_FRAME_GRAPH.value, 
                          MemoryProfilerFilePattern.MEMORY_HEAP_GID_GRAPH.value,
                          MemoryProfilerFilePattern.ALL_MEMORY_GRAPH.value], 
                         src_bundle)
        self._output_format = output_format

    def _fetch_memory_footprint(self) -> JsonFile:
        files = self._src_bundle.get_files(MemoryProfilerFilePattern.MEMORY_FOOTPRINT.value)
        if len(files) > 1:
            logger.error(f"[ERROR] Multiple instance files were found in folder {self._src_bundle.get_bundle_entry().absolute_path}")
            exit(1)
        return files[0]

    def generate(self):
        instance_file = self._fetch_memory_footprint()
        for device_id, device_json in instance_file["devices"].items():
            for heap_id, heap_memory_json in device_json["heap_memory_footprints"].items():
                if len(heap_memory_json["gid_footprints"]) > 0:
                    self.generate_graph(device_id, heap_id, heap_memory_json, output_format=self._output_format)
    
    def generate_graph(self, device_id : str, heap_id : str, heap_memory_profiler, output_format : str) -> List[str]:
        gb_formatter = FuncFormatter(lambda value, tick_number : f'{value:.2f} GB')
        gid_footprints = heap_memory_profiler["gid_footprints"]
        gid_array = [footprint["gid"] for footprint in gid_footprints]
        gid_graph_path = MemoryProfilerFilePattern.MEMORY_HEAP_GID_GRAPH.value.fill([f"{self._dst_bundle.get_bundle_entry().absolute_path}/", device_id, heap_id, output_format])
        matplotlib.use('agg')
        plt.figure()
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_alloc_mem_size"]) for footprint in gid_footprints], label="Total footprint")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_buf_mem_size"]) for footprint in gid_footprints], label="Buffer")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_img_mem_size"]) for footprint in gid_footprints], label="Image")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_as_mem_size"]) for footprint in gid_footprints], label="Total AS")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_tlas_size"]) for footprint in gid_footprints], label="TLAS")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_blas_size"]) for footprint in gid_footprints], label="BLAS")
        plt.plot(gid_array, [self.bytes_to_gb(footprint["total_bound_scrt_buf_size"]) for footprint in gid_footprints], label="Scratch buffer")
        plt.plot(gid_array, [self.bytes_to_gb(footprint.get("total_bound_tensor_mem_size", 0)) for footprint in gid_footprints], label="Tensor")
        plt.plot(gid_array, [self.bytes_to_gb(footprint.get("total_bound_data_graph_session_mem_size", 0)) for footprint in gid_footprints], label="Data graph session")
        total_as_mem = [
            footprint.get("total_bound_as_mem_size", 0) + footprint.get("total_bound_scrt_buf_size", 0)
            for footprint in gid_footprints
        ]
        plt.plot(
            gid_array,
            [self.bytes_to_gb(val) for val in total_as_mem],
            label="Total AS(mem+scratch)"
        )
        total_omm_mem = [
            footprint.get("total_bound_omm_mem_size", 0) + footprint.get("total_bound_omm_scrt_buf_size", 0)
            for footprint in gid_footprints
        ]
        plt.plot(
            gid_array,
            [self.bytes_to_gb(val) for val in total_omm_mem],
            label="Total OMM(mem+scratch)"
        )
        total_rt_mem = [as_val + omm_val for as_val, omm_val in zip(total_as_mem, total_omm_mem)]
        plt.plot(
            gid_array,
            [self.bytes_to_gb(val) for val in total_rt_mem],
            label="Total RT(mem+scratch)"
        )
        total_ngp_mem = [
            footprint.get("total_bound_tensor_mem_size", 0) + footprint.get("total_bound_data_graph_session_mem_size", 0)
            for footprint in gid_footprints
        ]
        plt.plot(
            gid_array,
            [self.bytes_to_gb(val) for val in total_ngp_mem],
            label="Total NGP"
        )
        plt.ticklabel_format(style='plain', axis='x')
        plt.locator_params(axis='x', nbins=6)
        plt.legend(loc="upper right", bbox_to_anchor=(1.35, 1))
        plt.gca().yaxis.set_major_formatter(gb_formatter)
        plt.xlabel("Gid")
        plt.ylabel("Size")
        plt.savefig(gid_graph_path, format=output_format, bbox_inches='tight')

        frame_footprints = heap_memory_profiler["frame_footprints"]
        frame_array = [footprint["frame"] for footprint in frame_footprints]
        frame_graph_path = MemoryProfilerFilePattern.MEMORY_HEAP_FRAME_GRAPH.value.fill([f"{self._dst_bundle.get_bundle_entry().absolute_path}/", device_id, heap_id, output_format])
        plt.figure()
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_alloc_mem_size"]) for footprint in frame_footprints], label="Total footprint")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_buf_mem_size"]) for footprint in frame_footprints], label="Buffer")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_img_mem_size"]) for footprint in frame_footprints], label="Image")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_as_mem_size"]) for footprint in frame_footprints], label="Total AS")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_tlas_size"]) for footprint in frame_footprints], label="TLAS")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_blas_size"]) for footprint in frame_footprints], label="BLAS")
        plt.plot(frame_array, [self.bytes_to_gb(footprint["total_bound_scrt_buf_size"]) for footprint in frame_footprints], label="Scratch buffer")
        plt.plot(frame_array, [self.bytes_to_gb(footprint.get("total_bound_tensor_mem_size", 0)) for footprint in frame_footprints], label="Tensor")
        plt.plot(frame_array, [self.bytes_to_gb(footprint.get("total_bound_data_graph_session_mem_size", 0)) for footprint in frame_footprints], label="Data graph session")
        total_as_mem_f = [
            footprint.get("total_bound_as_mem_size", 0) + footprint.get("total_bound_scrt_buf_size", 0)
            for footprint in frame_footprints
        ]
        plt.plot(
            frame_array,
            [self.bytes_to_gb(val) for val in total_as_mem_f],
            label="Total AS(mem+scratch)"
        )
        total_omm_mem_f = [
            footprint.get("total_bound_omm_mem_size", 0) + footprint.get("total_bound_omm_scrt_buf_size", 0)
            for footprint in frame_footprints
        ]
        plt.plot(
            frame_array,
            [self.bytes_to_gb(val) for val in total_omm_mem_f],
            label="Total OMM(mem+scratch)"
        )
        total_rt_mem_f = [as_val + omm_val for as_val, omm_val in zip(total_as_mem_f, total_omm_mem_f)]
        plt.plot(
            frame_array,
            [self.bytes_to_gb(val) for val in total_rt_mem_f],
            label="Total RT(mem+scratch)"
        )
        total_ngp_mem_f = [
            footprint.get("total_bound_tensor_mem_size", 0) + footprint.get("total_bound_data_graph_session_mem_size", 0)
            for footprint in frame_footprints
        ]
        plt.plot(
            frame_array,
            [self.bytes_to_gb(val) for val in total_ngp_mem_f],
            label="Total NGP"
        )
        plt.ticklabel_format(style='plain', axis='x')
        plt.locator_params(axis='x', nbins=6)
        plt.legend(loc="upper right", bbox_to_anchor=(1.35, 1))
        plt.gca().yaxis.set_major_formatter(gb_formatter)
        plt.xlabel("Frame")
        plt.ylabel("Size")
        plt.savefig(frame_graph_path, format=output_format, bbox_inches='tight')
        return [gid_graph_path, frame_graph_path]

    def bytes_to_gb(self, value : int):
        return value / math.pow(1024, 3)
    
class RenderpassGraphGenerator(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, output_format : str = "svg"):
        dst_patterns.append(CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value)
        super().__init__(src_bundle, dst_patterns, dst_bundle)
        self._output_format = output_format
        self._output_entry_path = CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value.fill([f"{self._dst_bundle.get_bundle_entry().absolute_path}/", ""])

    def pack(self):
        for pattern in self._dst_patterns:
            if pattern == CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value:
                self._dst_bundle.add_files(pattern, verbosity=True)
            else:
                self._dst_bundle.add_files(pattern, relative_path=CoreAnalyzerFilePattern.ALL_DEP_GRAPHS.value.flag, verbosity=True)

    def _fetch_rp_graph(self) -> JsonFile:
        files = self._src_bundle.get_files(CoreAnalyzerFilePattern.RP_GRAPH.value)
        if len(files) > 1:
            logger.error(f"[ERROR] Multiple instance files were found in folder {self._src_bundle.get_bundle_entry().absolute_path}")
            exit(1)
        return files[0]

    def _render_graph(self, nx_graph, dot):
        """Renders a networkx graph using graphviz."""
        for node in nx_graph.nodes(data=True):
            dot.node(node[0], **node[1])
        for edge in nx_graph.edges():
            dot.edge(edge[0], edge[1])

    @staticmethod
    def generate_table_tag(rows: List[str]) -> str:
        table = ET.Element("table", {"border": "0", "cellborder": "1", "cellspacing": "0", "cellpadding": "4"})
        for text in rows:
            row = ET.SubElement(table, "tr")
            cell = ET.SubElement(row, "td", {"align": "center", "colspan": "9"})
            cell.text = text
        return ET.tostring(table, encoding="unicode")

    @staticmethod
    def compute_info_rows(compute_info) -> List[str]:
        if compute_info.get('is_indirect', False):
            group_str = "(GroupX, GroupY, GroupZ) = unknown"
        else:
            group_str = f"(GroupX, GroupY, GroupZ) = ({compute_info['group_x']}, {compute_info['group_y']}, {compute_info['group_z']})"
        return [
            group_str,
            f"(LocalX, LocalY, localZ) = ({compute_info['local_x']}, {compute_info['local_y']}, {compute_info['local_z']})"
        ]

    def _get_nodes(self, frame):
        """Returns a set of all nodes in a frame."""
        nodes = set()
        for edge in frame.get("edges", []):
            nodes.update([f"{edge['src_frame']}-{edge['src_node']}", f"{edge['dst_frame']}-{edge['dst_node']}"])
        return nodes

    def _generate_tag(self, node):
        """Generates a tag for a node based on its flags and extra info."""
        flags = [flag.strip() for flag in node["flags"].split("|") if flag.strip()]
        pass_type = "|".join([FlagInfo.get_flag_info(flag)[0] for flag in flags]) if flags else FlagInfo.DEFAULT_FLAG
        rows = [f"Pass {node['index']}", pass_type]
        if any(flag not in FlagInfo.FLAG_INFO for flag in flags):
            rows.append(node["flags"])
        extra_info = node.get("extra_info", {})
        if extra_info.get("graphics_pass") is not None:
            rows.append(f"Resolution {extra_info['graphics_pass']['resolution']}")
        elif extra_info.get("compute_pass") is not None:
            rows.extend(self.compute_info_rows(extra_info["compute_pass"]))
        return self.generate_table_tag(rows)

class GraphAttributesBuilder:
    """
    Graph attributes builder for Phase 2.
    
    Constructs Graphviz attributes for nodes and edges based on Vulkan semantics,
    enabling proper visual representation of the dependency graph.
    """
    
    def __init__(self):
        """Initialize the graph attributes builder."""
        pass
    
    def parse_qualified_node(self, node_name: str) -> tuple:
        """
        Parse qualified node name (fX_nY format).
        
        Args:
            node_name: Qualified node name (e.g., "f0_n5")
            
        Returns:
            Tuple of (frame_id, node_index) as integers
            
        Example:
            frame_id, node_index = parse_qualified_node("f0_n5")
            # Returns: (0, 5)
        """
        import re
        match = re.match(r'f(\d+)_n(\d+)', node_name)
        if match:
            return int(match.group(1)), int(match.group(2))
        return 0, 0
    
    def get_node_color_from_flags(self, flags_str: str) -> str:
        """
        Get node color from flag information.
        
        Args:
            flags_str: Pipe-separated flags string (e.g., "graphics_pipeline|render_target")
            
        Returns:
            Hex color code (e.g., "#FF0000")
        """
        flags = [flag.strip() for flag in flags_str.split("|") if flag.strip()]
        if flags:
            # Get first flag's color
            for flag in flags:
                if flag in FlagInfo.FLAG_INFO:
                    return FlagInfo.FLAG_INFO[flag][1]
        # Default color for unknown flags
        return FlagInfo.FLAG_INFO.get(FlagInfo.DEFAULT_FLAG, ["", "#808080"])[1]
    
    def generate_node_html_table(self, node: Node) -> str:
        """
        Generate HTML table label for node with pass information.
        
        Includes:
        - Pass index and pass type
        - Graphics/Compute pass specific info (resolution, group dimensions)
        - Flag information if flags not in standard set
        
        Args:
            node: Node data
            
        Returns:
            HTML table string for use as Graphviz label
            
        Example:
            label = generate_node_html_table(node_data)
            # Returns: <table>...Pass 0...graphics_pipeline...</table>
        """
        rows = []
        
        # Row 1: Pass index
        rows.append(f"Pass {node.index}")
        
        # Row 2: Pass type (from flags)
        flags = [flag.strip() for flag in node.flags.split("|") if flag.strip()]
        if flags:
            pass_types = []
            for flag in flags:
                if flag in FlagInfo.FLAG_INFO:
                    pass_types.append(FlagInfo.FLAG_INFO[flag][0])
            pass_type_str = "|".join(pass_types) if pass_types else "Unknown"
        else:
            pass_type_str = FlagInfo.FLAG_INFO[FlagInfo.DEFAULT_FLAG][0]
        rows.append(pass_type_str)
        
        # Row 3: Non-standard flags (if present)
        non_standard_flags = [f for f in flags if f not in FlagInfo.FLAG_INFO]
        if non_standard_flags:
            rows.append(node.flags)
        
        # Extra rows: Graphics/Compute specific info
        extra_info = node.extra_info
        if extra_info and extra_info.graphics_pass:
            graphics = extra_info.graphics_pass
            rows.append(f"Resolution {graphics.output_info.resolution}")
        elif extra_info and extra_info.compute_pass:
            compute = extra_info.compute_pass
            if compute.is_indirect:
                rows.append("(GroupX, GroupY, GroupZ) = unknown")
            else:
                rows.append(f"(GroupX, GroupY, GroupZ) = ({compute.group_x}, {compute.group_y}, {compute.group_z})")
            rows.append(f"(LocalX, LocalY, LocalZ) = ({compute.local_x}, {compute.local_y}, {compute.local_z})")
        
        return self.generate_html_table(rows)
    
    def build_node_graphviz_attrs(self, node: Node) -> Dict:
        """
        Build Graphviz node attributes from node data.
        
        Constructs complete node attributes including color from flags,
        shape, style, and HTML table label.
        
        Args:
            node: Node data dictionary
            node_info: Additional node information (optional)
            
        Returns:
            Dictionary of Graphviz node attributes
            
        Example:
            attrs = build_node_graphviz_attrs(node_data)
            # Returns: {
            #   'shape': 'box',
            #   'style': 'filled',
            #   'fillcolor': '#FF0000',
            #   'label': '<table>...'
            # }
        """
        # Get color from flags
        flags_str = node.flags
        color = self.get_node_color_from_flags(flags_str)
        
        # Generate HTML table label
        html_label = self.generate_node_html_table(node)
        
        # Build attributes dictionary
        attrs = {
            "shape": "box",
            "style": "filled",
            "fillcolor": color,
            "label": f"<{html_label}>"
        }
        return attrs
    
    def get_edge_style(self, src_type: str, dst_type: str, edge: ProcessedEdge, force_solid: bool = False, show_validation: bool = True) -> Dict:
        """
        Get edge style based on access types and edge transformation flags.
        Matches golden graph style: black edges, dashed for transformed/indirect.
        
        Args:
            src_type: Source access type ("R", "W", "RW", "U")
            dst_type: Destination access type
            edge: ProcessedEdge object
            force_solid: If True, force solid style (for merged edges with solid component)
            show_validation: If True, mark invalid edges in red with warning symbol (default: True)
            
        Returns:
            Dictionary of Graphviz edge attributes
        """
        # Determine style: dashed for transformed/aggregated edges, solid otherwise
        if force_solid:
            style = "solid"
        elif src_type == "R" and dst_type == "R":
            style = "dashed"
        else:
            style = "solid"
        
        # Use black color to match golden graph (all_black_edges=True)
        color = "black"
        edge_label = ""
        edge_fontsize = None
        edge_fontname = None
        
        # Check barrier validation and style edges based on validation state
        if show_validation:
            if edge.validation_state == ValidationState.INVALID:
                # Confirmed issue: red edge with warning symbol
                color = "red"
                # Use Graphviz HTML-like label to color the warning symbol red while
                # keeping the edge color for the line itself. This sets a large
                # fontsize for visibility and adds a tooltip via 'xlabel'. Some
                # renderers may ignore 'fontsize' on label, so we also set 'fontname'.
                # The label uses <FONT COLOR="..."> inside an HTML-like label.
                edge_label = "<<FONT COLOR=\"red\">⚠</FONT>>"
                edge_fontsize = "24"
                edge_fontname = "Arial"
            elif edge.validation_state == ValidationState.FILTERED_FALSE_POSITIVE:
                # Likely false positive: yellow/goldenrod edge, no warning symbol
                color = "#DAA520"  # Goldenrod - visible but not alarming
        
        attrs = {
            "color": color,
            "style": style,
            "label": edge_label
        }
        if edge_fontsize:
            attrs["fontsize"] = edge_fontsize
            attrs["fontname"] = edge_fontname
        return attrs
    
    def generate_html_table(self, rows: List[str]) -> str:
        """
        Generate HTML table markup for node labels.
        
        Args:
            rows: List of row text strings
            
        Returns:
            HTML table string
        """
        table = ET.Element("table", {"border": "0", "cellborder": "1", "cellspacing": "0", "cellpadding": "4"})
        for text in rows:
            row = ET.SubElement(table, "tr")
            cell = ET.SubElement(row, "td", {"align": "center"})
            cell.text = str(text)
        return ET.tostring(table, encoding="unicode")

    def build_node_attributes(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build complete node attributes for graph rendering.
        
        Constructs a comprehensive attribute dictionary containing:
        - Visual properties: color (from flags), shape, style
        - Content: label with pass info and extra details
        - Metadata: frame_id, node_index for reference
        
        Args:
            node (Dict[str, Any]): Node data with 'index', 'flags', 'extra_info' keys.
            
        Returns:
            Dict[str, Any]: Complete node attributes dictionary with keys:
                - frame_id: Frame ID
                - node_index: Node index
                - color: Hex color from flags
                - shape: 'box'
                - style: 'filled'
                - label: Simple pass label
                - html_label: HTML table label for Graphviz
                
        Example:
            attrs = builder.build_node_attributes(node_dict)
            # Returns: {
            #   'frame_id': 0, 'node_index': 5,
            #   'color': '#FF0000', 'shape': 'box', 'style': 'filled',
            #   'label': 'Pass 5 | GraphicsPass | Resolution 1920x1080',
            #   'html_label': '<table>...'
            # }
        """
        # Extract basic info
        frame_id = node.get('frame_id', 0)
        node_index = node.get('index', 0)
        
        # Get color from flags
        flags_str = node.get('flags', FlagInfo.DEFAULT_FLAG)
        color = self.get_node_color_from_flags(flags_str)
        
        # Generate HTML label
        html_label = self.generate_node_html_table(node, node.get('extra_info', {}))
        
        # Build attributes dictionary
        attrs = {
            'frame_id': frame_id,
            'node_index': node_index,
            'color': color,
            'shape': 'box',
            'style': 'filled',
            'label': f"Pass {node_index}",
            'html_label': f"<{html_label}>"
        }
        
        return attrs

    def bold_node_label(self, attrs: Dict) -> Dict:
        """
        Bold all <td> text in a Graphviz HTML-like label (e.g., <table>...</table>).
        Safe fallback: if parsing fails, return attrs unchanged.
        """
        label = attrs.get("label", "")
        if not (isinstance(label, str) and label.startswith("<") and label.endswith(">")):
            return attrs

        html = label[1:-1]  # strip outer <>
        try:
            root = ET.fromstring(html)
        except Exception:
            return attrs

        for td in root.iter("td"):
            if td.text and td.text.strip():
                text = td.text
                td.text = None
                b = ET.SubElement(td, "B")
                b.text = text

        new_attrs = dict(attrs)
        new_attrs["label"] = f"<{ET.tostring(root, encoding='unicode')}>"
        return new_attrs

class DependencyGraphGenerator(RenderpassGraphGenerator):
    """
    Existing generator extended with:
      - full dependency graph output (unchanged)
      - local graphs output for each node in main frame
    """

    def __init__(
        self,
        src_bundle: FileBundle,
        dst_patterns: List[FilePattern],
        dst_bundle: FileBundle,
        output_format: str = "svg",
        generate_local_graphs: bool = True,
        local_graphs_dirname: str = "local_graphs",
        local_workers: Optional[int] = None,
    ):
        super().__init__(
            src_bundle,
            [CoreAnalyzerFilePattern.DEPENDENCY_GRAPH.value,
             CoreAnalyzerFilePattern.DEPENDENCY_LOCAL_GRAPH.value],
            dst_bundle,
            output_format
        )
        self.attrs_builder = GraphAttributesBuilder()

        # compare dump (existing)
        self._cmp_dump_dir = os.getenv("RR_COMPARE_DUMP_DIR", "").strip() or None

        # local graphs config (new)
        self.generate_local_graphs = generate_local_graphs
        self.local_graphs_dirname = local_graphs_dirname
        self.local_builder = LocalGraphBuilder(self.attrs_builder)
        self.local_workers = local_workers or max(1, (os.cpu_count() or 4) // 2)

        # Layer 1 rp_parser hook (existing)
        self.rp_parser = None

    def _infer_access_type(self, is_read: bool, is_write: bool) -> str:
        """
        Infer access type from read/write flags.
        
        Args:
            is_read: Whether read access is present
            is_write: Whether write access is present
            
        Returns:
            Access type: "R" (read), "W" (write), "RW" (read-write), or "U" (unknown)
        """
        if is_read and is_write:
            return "RW"
        elif is_read:
            return "R"
        elif is_write:
            return "W"
        else:
            return "U"
    
    def _infer_access_type_from_flags(self, is_read: bool, is_write: bool) -> str:
        """Alias for _infer_access_type for clarity."""
        return self._infer_access_type(is_read, is_write)
    
    def _layer1_extract_edges_from_parser(self, frame_id: int) -> List[Dict]:
        """
        Extract edges from RpResultDataParser for Phase 1 processing.
        
        Adapter method that converts Edge objects to dictionaries compatible
        with ProcessedEdge construction, inferring access types.
        
        Args:
            frame_id: Frame ID to extract edges from
            
        Returns:
            List of edge dictionaries with inferred access types
        """
        if not self.rp_parser:
            return []
        
        edges = []
        edge_objects = self.rp_parser.get_edges(frame_id)
        
        for edge in edge_objects:
            # Infer access types from boolean flags
            src_type = self._infer_access_type(edge.src_is_read, edge.src_is_write)
            dst_type = self._infer_access_type(edge.dst_is_read, edge.dst_is_write)
            
            # Build edge record from Edge object
            edge_record = {
                "src_node": edge.src_node,
                "dst_node": edge.dst_node,
                "src_frame": edge.src_frame,
                "dst_frame": edge.dst_frame,
                "src_type": src_type,
                "dst_type": dst_type,
                "resource": edge.resource,
                "src_access": edge.src_access,
                "src_stage": edge.src_stage,
                "dst_access": edge.dst_access,
                "dst_stage": edge.dst_stage,
                "layer": edge.layer,
                "mip_level": edge.mip_level,
                "has_buffer_range": edge.has_buffer_range,
                "buffer_offset": edge.buffer_offset,
                "buffer_size": edge.buffer_size,
            }
            edges.append(edge_record)
        
        return edges
    
    def _layer1_extract_barrier_validation_from_parser(self, frame_id: int) -> Dict[int, bool]:
        """
        Extract barrier validation from RpResultDataParser for Phase 1 processing.
        
        Adapter method that maps edge indices to validation status.
        
        Args:
            frame_id: Frame ID to extract validation results from
            
        Returns:
            Dictionary mapping edge_index → validation_passed (bool)
        """
        if not self.rp_parser:
            return {}
        
        validation_info = self.rp_parser.get_barrier_validation_info(frame_id)
        if not validation_info:
            return {}
        
        # Build edge_index → validation_passed mapping
        validation_map = {}
        for result in validation_info.results:
            validation_map[result.edge_index] = result.valid
        
        return validation_map
    
    def _build_resource_type_map(self, rp_data: RpResultData) -> Dict[str, str]:
        """Build a resource UID to resource type mapping."""
        resource_type_map = {}
        for device in rp_data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    for res_hdl, res_entry in node.input_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
                    for res_hdl, res_entry in node.output_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
        return resource_type_map

    def generate(self) -> List[GenericFile]:
        rp_graph_json = self._fetch_rp_graph().content
        rp_data = parse_json_to_dataclass(rp_graph_json)
        
        # Build resource type map and barrier filter for validation filtering
        resource_type_map = self._build_resource_type_map(rp_data)
        barrier_filter = BarrierValidationFilter(rp_data, resource_type_map)

        for device_key, device in rp_data.devices.items():
            # Build a fast lookup for cross-frame node metadata
            frames_by_id: Dict[int, Frame] = {fr.id: fr for fr in device.frames}

            for frame in device.frames:
                try:
                    frame_id = frame.id

                    # Phase 1: edges extraction (with filter applied)
                    all_edges = self._phase1_extract_edges(frame, barrier_filter)

                    # Main-frame-only edges for full graph rendering
                    main_frame_edges = [
                        pe for pe in all_edges
                        if pe.edge.src_frame == frame_id and pe.edge.dst_frame == frame_id
                    ]
                    logger.debug(
                        f"Frame {frame_id}: Total edges={len(all_edges)}, "
                        f"Main frame edges for rendering={len(main_frame_edges)}"
                    )

                    # Phase 2: full graph(s)
                    self._phase2_render_full_graphs(frame, main_frame_edges)

                    # Phase 2.5: local graphs for ALL nodes (new)
                    if self.generate_local_graphs:
                        self._phase2_render_all_local_graphs(
                            frame_data=frame,
                            all_edges=all_edges,
                            main_frame_edges=main_frame_edges,
                            frames_by_id=frames_by_id,
                            show_validation=True
                        )

                except Exception as e:
                    logger.error(f"Frame {frame.id} processing failed: {e}")
                    import traceback
                    traceback.print_exc()

        # follow existing behavior
        return []

    def _phase1_extract_edges(self, frame_data: Frame, barrier_filter: Optional[BarrierValidationFilter] = None) -> List[ProcessedEdge]:
        """
        Phase 1: Edge extraction and access type inference.
        
        Process raw edges from frame_data and build ProcessedEdge objects
        with inferred access types.
        
        Args:
            frame_data: Frame data dictionary from rp_graph.json
            
        Returns:
            List of ProcessedEdge objects with all 18 fields populated
        """
        edges = frame_data.edges
        processed_edges = []
        
        # Extract barrier validation info from frame_data if available
        # Handle both formats: dict with 'results' list or direct {edge_index: bool} map
        frame_id = frame_data.id
        
        # Build validation map: edge_index -> BarrierValidationResult
        validation_result_map = {val_res.edge_index: val_res for val_res in frame_data.barrier_validation}
        
        if validation_result_map:
            invalid_count = sum(1 for val_res in validation_result_map.values() if not val_res.valid)
            logger.debug(f"Frame {frame_id}: Barrier validation: {invalid_count} invalid edges out of {len(validation_result_map)}")
        
        for edge_idx, edge in enumerate(edges):
            # Infer access types from boolean flags
            src_is_read = edge.src_is_read
            src_is_write = edge.src_is_write
            dst_is_read = edge.dst_is_read
            dst_is_write = edge.dst_is_write
            
            src_type = self._infer_access_type_from_flags(src_is_read, src_is_write)
            dst_type = self._infer_access_type_from_flags(dst_is_read, dst_is_write)
            
            # Build ProcessedEdge with all required fields
            p_edge = ProcessedEdge(
                edge=edge,
                src_type=src_type,
                dst_type=dst_type
            )
            
            # Associate barrier validation - set validation state based on filter results
            if validation_result_map and edge_idx in validation_result_map:
                val_result = validation_result_map[edge_idx]
                if val_result.valid:
                    p_edge.validation_state = ValidationState.VALID
                else:
                    # Check if this invalid edge should be filtered (likely false positive)
                    if barrier_filter and barrier_filter.is_likely_false_positive(val_result, edge):
                        # Mark as filtered false positive - will show yellow edge
                        p_edge.validation_state = ValidationState.FILTERED_FALSE_POSITIVE
                    else:
                        # Confirmed issue - will show red edge with warning
                        p_edge.validation_state = ValidationState.INVALID
            
            processed_edges.append(p_edge)
        
        return processed_edges
    
    def _phase2_render_full_graphs(self, frame_data: Frame, edges: List[ProcessedEdge]):
        """
        Phase 2: Graph building + rendering.
        
        Build NetworkX graph from processed edges and render to SVG.
        Merges multiple edges between same nodes (prefers solid over dashed).
        
        Args:
            frame_data: Frame data dictionary
            edges: Main-frame-only edges (Phase 1 output)
        """
        # Build NetworkX graph
        dep_graph = nx.DiGraph()
        
        # Get main frame ID
        frame_id = frame_data.id
        
        # Edges are main-frame-only
        logger.debug(f"Frame {frame_id}: Building graph from {len(edges)} edges")
        
        # Build edge map to merge multiple edges between same node pairs
        # Key: (src_node, dst_node), Value: list of edges
        edge_map = {}
        for edge in edges:
            key = (edge.src_node, edge.dst_node)
            if key not in edge_map:
                edge_map[key] = []
            edge_map[key].append(edge)
        
        # Collect all nodes that appear in edges
        nodes_in_graph = set()
        for (src, dst) in edge_map.keys():
            nodes_in_graph.add(src)
            nodes_in_graph.add(dst)
        
        # Add nodes to graph (only those in main frame with edges)
        for node_idx in nodes_in_graph:
            node_id = f"f{frame_id}_n{node_idx}"
            node_data = frame_data.nodes[node_idx]
            attrs = self.attrs_builder.build_node_graphviz_attrs(node_data)
            dep_graph.add_node(node_id, **attrs)
        
        # Add merged edges to graph
        # Rule:
        #   - If any non-RR edge exists between (src,dst), force solid.
        #   - If only RR edges exist, keep dashed (GraphAttributesBuilder will render R->R as dashed).
        for (src, dst), edge_list in edge_map.items():
            src_node = f"f{frame_id}_n{src}"
            dst_node = f"f{frame_id}_n{dst}"
            
            # Find representative edge: prefer any non-RR edge
            has_solid = False
            representative = None
            for e in edge_list:
                if not (e.src_type == "R" and e.dst_type == "R"):
                    has_solid = True
                    representative = e
                    break
            
            if not representative:
                representative = edge_list[0]
            
            # Get edge style: if has solid edge, use solid style; otherwise use edge's style
            # show_validation=True is default behavior to match golden graph
            edge_attrs = self.attrs_builder.get_edge_style(
                representative.src_type, 
                representative.dst_type, 
                representative,
                force_solid=has_solid,
                show_validation=True
            )
            dep_graph.add_edge(src_node, dst_node, **edge_attrs)
        
        # Find connected components and render each
        sorted_components = sorted(
            nx.weakly_connected_components(dep_graph),
            key=lambda c: dep_graph.subgraph(c).number_of_nodes(),
            reverse=True
        )
        
        logger.debug(f"Frame {frame_id}: Graph has {dep_graph.number_of_nodes()} nodes, {dep_graph.number_of_edges()} edges, {len(sorted_components)} components")
        
        for i, component in enumerate(sorted_components):
            subgraph = dep_graph.subgraph(component).copy()
            if subgraph.number_of_nodes() > 0:
                suffix = f"_{i}" if len(sorted_components) > 1 else ""
                output_path = CoreAnalyzerFilePattern.DEPENDENCY_GRAPH.value.fill(
                    [self._output_entry_path, frame_id, suffix]
                )
                logger.debug(f"Rendering component {i}: {subgraph.number_of_nodes()} nodes, {subgraph.number_of_edges()} edges -> {output_path}.svg")
                self._render_graph_to_svg(subgraph, output_path)

    def _collect_main_frame_node_indices(self, frame_id: int, all_edges: List[ProcessedEdge]) -> List[int]:
        """
        Collect all node indices in main frame that appear in any edge (including cross-frame incident).
        This matches the typical 'nodes with connections' set and avoids generating empty graphs for isolated nodes.
        """
        node_set: Set[int] = set()
        for pe in all_edges:
            e = pe.edge
            if e.src_frame == frame_id:
                node_set.add(e.src_node)
            if e.dst_frame == frame_id:
                node_set.add(e.dst_node)
        return sorted(node_set)

    def _local_output_path(self, frame_id: int, node_idx: int) -> str:
        """
        Build an output path (without extension) for local graphs.
        Example:
          <output_entry>/local_graphs/frame<id>/local_node_<idx>
        """
        return CoreAnalyzerFilePattern.DEPENDENCY_LOCAL_GRAPH.value.fill(
            [self._output_entry_path, frame_id, node_idx, '']
        )

    def _phase2_render_all_local_graphs(
        self,
        frame_data: Frame,
        all_edges: List[ProcessedEdge],
        main_frame_edges: List[ProcessedEdge],
        frames_by_id: Dict[int, Frame],
        show_validation: bool = True,
    ):
        frame_id = frame_data.id
        node_indices = self._collect_main_frame_node_indices(frame_id, all_edges)
        logger.debug(f"Frame {frame_id}: Generating local graphs for {len(node_indices)} nodes...")

        # Parallel render one local graph
        def _render_one(node_idx: int):
            g = self.local_builder.build_local_graph(
                main_frame=frame_id,
                target_node_idx=node_idx,
                frame_nodes=frame_data.nodes,
                main_frame_edges=main_frame_edges,
                all_edges=all_edges,
                frames_by_id=frames_by_id,
                show_validation=show_validation
            )
            # Only render non-empty graphs (at least have target)
            out_path = self._local_output_path(frame_id, node_idx)
            self._render_graph_to_svg(g, out_path)
        
        for idx in node_indices:
            _render_one(idx)  # Single-threaded

        logger.debug(f"Frame {frame_id}: Local graphs done. Output under {self.local_graphs_dirname}/frame{frame_id}/")

    def _render_graph_to_svg(self, graph, output_path: str):
        """
        Render NetworkX graph to SVG using Graphviz.
        
        Args:
            graph: NetworkX DiGraph to render
            output_path: Output path without extension
        """
        dot = Digraph(format=self._output_format)
        
        # Add nodes
        for node, attrs in graph.nodes(data=True):
            dot.node(str(node), **attrs)
        
        # Add edges
        for src, dst, attrs in graph.edges(data=True):
            dot.edge(str(src), str(dst), **attrs)

        # Render legend in top-left when needed
        self._apply_legend_to_dot(dot, graph)

        rendered_output_path = f"{output_path}.{self._output_format}"
        os.makedirs(os.path.dirname(rendered_output_path), exist_ok=True)

        # graphviz.render() spawns a child process that ThreadPoolExecutor cannot kill on timeout.
        # Write the source explicitly and use subprocess timeouts so pathological graphs do not
        # leave runaway dot processes behind.
        with open(output_path, "w", encoding="utf-8") as graph_source_file:
            graph_source_file.write(dot.source)

        attempted_engines: List[str] = []
        last_error_message = ""
        try:
            for engine_name, timeout_seconds in GRAPHVIZ_RENDER_ATTEMPTS:
                attempted_engines.append(engine_name)
                if os.path.exists(rendered_output_path):
                    os.remove(rendered_output_path)

                try:
                    subprocess.run(
                        [engine_name, f"-T{self._output_format}", "-o", rendered_output_path, output_path],
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=timeout_seconds,
                    )

                    if engine_name != "dot":
                        logger.warning(
                            f"[WARN] Graphviz render for {rendered_output_path} fell back to {engine_name}."
                        )
                    return
                except FileNotFoundError:
                    last_error_message = f"renderer {engine_name} is unavailable"
                    logger.warning(
                        f"[WARN] Graphviz renderer {engine_name} is unavailable for {rendered_output_path}."
                    )
                except subprocess.TimeoutExpired as exception:
                    last_error_message = self._summarize_graphviz_stderr(exception.stderr)
                    logger.warning(
                        f"[WARN] Graphviz renderer {engine_name} timed out after "
                        f"{timeout_seconds}s for {rendered_output_path}."
                    )
                except subprocess.CalledProcessError as exception:
                    last_error_message = self._summarize_graphviz_stderr(exception.stderr)
                    logger.warning(
                        f"[WARN] Graphviz renderer {engine_name} failed for {rendered_output_path}: "
                        f"{last_error_message}"
                    )

            self._write_graphviz_failure_placeholder(
                rendered_output_path,
                attempted_engines,
                last_error_message,
            )
            logger.error(
                f"[ERROR] Graphviz render failed for {rendered_output_path} after trying "
                f"{', '.join(attempted_engines)}."
            )
        finally:
            if os.path.exists(output_path):
                os.remove(output_path)

    @staticmethod
    def _summarize_graphviz_stderr(stderr: Optional[str]) -> str:
        if not stderr:
            return ""
        stderr_lines = [line.strip() for line in stderr.splitlines() if line.strip()]
        return " | ".join(stderr_lines[-3:])

    @staticmethod
    def _write_graphviz_failure_placeholder(
        rendered_output_path: str,
        attempted_engines: List[str],
        last_error_message: str,
    ):
        engine_summary = ", ".join(attempted_engines) if attempted_engines else "none"
        detail_summary = last_error_message or "No renderer produced an SVG."
        placeholder_svg = (
            "<svg xmlns='http://www.w3.org/2000/svg' width='1200' height='140'>"
            "<rect width='100%' height='100%' fill='white' stroke='#c00' stroke-width='2'/>"
            "<text x='20' y='44' fill='#c00' font-size='24' font-family='Helvetica'>"
            "Dependency graph render failed"
            "</text>"
            f"<text x='20' y='82' fill='#222' font-size='18' font-family='Helvetica'>"
            f"Tried renderers: {html.escape(engine_summary)}"
            "</text>"
            f"<text x='20' y='116' fill='#444' font-size='16' font-family='Helvetica'>"
            f"{html.escape(detail_summary)}"
            "</text>"
            "</svg>"
        )

        with open(rendered_output_path, "w", encoding="utf-8") as placeholder_file:
            placeholder_file.write(placeholder_svg)
    
    def _build_graph_legend_text(self, graph, font_size: int = 13, font_name: str = "Helvetica") -> str:
        """
        Build legend text based on actual rendered edge styles/labels.
        Only returns non-empty string when dashed edges or warning symbols exist.
        """
        has_dashed = False
        has_warn = False
        has_solid = False
        has_filtered = False

        for _u, _v, attrs in graph.edges(data=True):
            style = attrs.get("style", "")
            color = attrs.get("color", "")
            label = attrs.get("label", "")

            if style == "dashed":
                has_dashed = True
            elif style == "solid":
                has_solid = True

            # warning: either explicit label or red coloring
            if "⚠" in label:
                has_warn = True
            
            # filtered false positive: goldenrod/yellow color
            if color == "#DAA520":
                has_filtered = True

        # Only show legend when there is something to explain (solid, dashed, warning, or filtered)
        if not (has_solid or has_dashed or has_warn or has_filtered):
            return ""

        lines = []
        lines.append("⚫ ━━━ : Requires explicit synchronization upon resource access.")
        lines.append("⚫ ┄┄┄ : Does not require additional synchronization upon resource access (e.g., a read-read access pattern).")
        lines.append("🔴 ━━━ ⚠ : Resource dependency with incomplete or missing synchronization.")
        lines.append("🟡 ━━━ : Resource dependency with incomplete or missing synchronization (likely false positive - safe to ignore, commonly no quality impact).")

        # TABLE with no border, compact padding
        table = ET.Element("TABLE", {
            "BORDER": "0",
            "CELLBORDER": "0",
            "CELLSPACING": "0",
            "CELLPADDING": "2",
        })

        for line in lines:
            tr = ET.SubElement(table, "TR")
            # ALIGN="LEFT" ensures left alignment per row
            td = ET.SubElement(tr, "TD", {"ALIGN": "LEFT"})
            # Use <FONT> to control legend typography, color, and bold
            font = ET.SubElement(td, "FONT", {
                "POINT-SIZE": str(font_size),
                "FACE": font_name,
                "COLOR": "black"
            })
            b = ET.SubElement(font, "B")
            b.text = line  # bold text

        # Graphviz accepts HTML-like labels wrapped in a single angle-bracket block
        html = ET.tostring(table, encoding="unicode")
        return f"<{html}>"

    def _apply_legend_to_dot(self, dot: Digraph, graph):
        legend = self._build_graph_legend_text(graph)
        if not legend:
            return

        # Put legend at top-left corner
        dot.attr(
            label=legend,
            labelloc="t",
            labeljust="l",  # left
            pad="0.1",
            margin="0.05"
        )

class LocalGraphBuilder:
    """
    Build a local (1-hop) dependency view for a target node.
    - Main-frame adjacency uses main-frame edges (Phase 1 output)
    - Cross-frame adjacency uses raw all_edges (Phase 1 output) and keeps only direct connections
    """

    def __init__(self, attrs_builder: "GraphAttributesBuilder"):
        self.attrs_builder = attrs_builder

    @staticmethod
    def _qnode(frame_id: int, node_idx: int) -> str:
        return f"f{frame_id}_n{node_idx}"

    @staticmethod
    def _split_qnode(q: str) -> Tuple[Optional[int], Optional[int]]:
        m = re.match(r"f(\d+)_n(\d+)$", q)
        if not m:
            return None, None
        return int(m.group(1)), int(m.group(2))

    def _collect_main_neighbors(self, target: int, main_frame_edges: List["ProcessedEdge"]) -> Set[int]:
        """1-hop neighbors inside main frame from main-frame edges."""
        nbrs: Set[int] = set()
        for pe in main_frame_edges:
            s = pe.edge.src_node
            d = pe.edge.dst_node
            if s == target:
                nbrs.add(d)
            elif d == target:
                nbrs.add(s)
        return nbrs

    def _collect_cross_neighbors(
        self,
        main_frame: int,
        target: int,
        all_edges: List["ProcessedEdge"],
    ) -> Set[Tuple[int, int]]:
        """
        Direct cross-frame neighbors from raw edges.
        Return set of (other_frame_id, other_node_idx).
        """
        nbrs: Set[Tuple[int, int]] = set()
        for pe in all_edges:
            e = pe.edge
            if e.src_frame == e.dst_frame:
                continue  # not cross-frame
            # Only consider edges incident to target in main frame
            if e.src_frame == main_frame and e.src_node == target:
                nbrs.add((e.dst_frame, e.dst_node))
            elif e.dst_frame == main_frame and e.dst_node == target:
                nbrs.add((e.src_frame, e.src_node))
        return nbrs

    def _build_cross_frame_node_attrs(self, frame_id: int, node_idx: int) -> Dict:
        """
        Cross-frame node styling:
        - use cross_frame fillcolor
        - label shows Frame + Pass
        """
        fill = FlagInfo.get_flag_info("cross_frame")[1] if "cross_frame" in FlagInfo.FLAG_INFO else "#FFFFE0"
        rows = [f"Frame {frame_id}", f"Pass {node_idx}"]
        html = self.attrs_builder.generate_html_table(rows)
        return {
            "shape": "box",
            "style": "filled",
            "fillcolor": fill,
            "label": f"<{html}>",
        }

    def build_local_graph(
        self,
        main_frame: int,
        target_node_idx: int,
        frame_nodes: List["Node"],
        main_frame_edges: List["ProcessedEdge"],  # main-frame-only edges (Phase 1 output)
        all_edges: List["ProcessedEdge"],         # raw edges including cross-frame (Phase 1 output)
        frames_by_id: Dict[int, "Frame"],         # for cross-frame node lookup if needed
        show_validation: bool = True,
    ) -> nx.DiGraph:
        """
        Build a small DiGraph containing:
          - target node
          - its 1-hop neighbors (main frame from processed edges + cross-frame from raw edges)
          - only edges directly incident to target (target<->neighbor)
        """

        target_q = self._qnode(main_frame, target_node_idx)

        # 1) neighbors
        main_neighbors = self._collect_main_neighbors(target_node_idx, main_frame_edges)
        cross_neighbors = self._collect_cross_neighbors(main_frame, target_node_idx, all_edges)

        # 2) node set (qualified names)
        node_qnames: Set[str] = {target_q}
        for n in main_neighbors:
            node_qnames.add(self._qnode(main_frame, n))
        for f_id, n in cross_neighbors:
            node_qnames.add(self._qnode(f_id, n))

        # 3) edge set: only edges incident to target
        chosen_edges: List[ProcessedEdge] = []

        # 3.1 main-frame edges: from main_frame_edges
        for pe in main_frame_edges:
            s = pe.edge.src_node
            d = pe.edge.dst_node
            if s == target_node_idx and d in main_neighbors:
                chosen_edges.append(pe)
            elif d == target_node_idx and s in main_neighbors:
                chosen_edges.append(pe)

        # 3.2 cross-frame edges: from all_edges, but only cross-frame incident to target
        for pe in all_edges:
            e = pe.edge
            if e.src_frame == e.dst_frame:
                continue
            if e.src_frame == main_frame and e.src_node == target_node_idx:
                if (e.dst_frame, e.dst_node) in cross_neighbors:
                    chosen_edges.append(pe)
            elif e.dst_frame == main_frame and e.dst_node == target_node_idx:
                if (e.src_frame, e.src_node) in cross_neighbors:
                    chosen_edges.append(pe)

        # 4) build graph
        g = nx.DiGraph()

        # 4.1 add nodes with attrs
        # main-frame nodes: use frame_nodes
        for q in node_qnames:
            f_id, n_idx = self._split_qnode(q)
            if f_id is None or n_idx is None:
                continue

            if f_id == main_frame:
                # Use main frame's node data if available
                if 0 <= n_idx < len(frame_nodes):
                    attrs = self.attrs_builder.build_node_graphviz_attrs(frame_nodes[n_idx])
                else:
                    # fallback
                    attrs = {"shape": "box", "style": "filled", "fillcolor": "#D3D3D3", "label": q}
            else:
                # Cross-frame: try to get real node for richer label, otherwise placeholder
                other_frame = frames_by_id.get(f_id)
                if other_frame and 0 <= n_idx < len(other_frame.nodes):
                    attrs = self.attrs_builder.build_node_graphviz_attrs(other_frame.nodes[n_idx])
                    # Force cross-frame fillcolor to avoid confusion with main frame
                    attrs["fillcolor"] = FlagInfo.get_flag_info("cross_frame")[1] if "cross_frame" in FlagInfo.FLAG_INFO else "#FFFFE0"
                else:
                    attrs = self._build_cross_frame_node_attrs(f_id, n_idx)

            # highlight target node (border)
            if q == target_q:
                attrs = self.attrs_builder.bold_node_label(attrs)
                attrs = dict(attrs)
                attrs["penwidth"] = "2"
                attrs["color"] = "black"

            g.add_node(q, **attrs)

        # 4.2 merge edges by (src_q, dst_q), prefer solid representative
        edge_map: Dict[Tuple[str, str], List[ProcessedEdge]] = {}
        for pe in chosen_edges:
            e = pe.edge
            src_q = self._qnode(e.src_frame, e.src_node)
            dst_q = self._qnode(e.dst_frame, e.dst_node)
            if src_q in node_qnames and dst_q in node_qnames:
                edge_map.setdefault((src_q, dst_q), []).append(pe)

        for (src_q, dst_q), pelist in edge_map.items():
            # Same rule as full graph:
            # If any non-RR exists between these nodes, force solid; otherwise RR stays dashed.
            has_solid = any(not (pe.src_type == "R" and pe.dst_type == "R") for pe in pelist)
            rep = next((pe for pe in pelist if not (pe.src_type == "R" and pe.dst_type == "R")), pelist[0])

            edge_attrs = self.attrs_builder.get_edge_style(
                rep.src_type, rep.dst_type, rep,
                force_solid=has_solid,
                show_validation=show_validation
            )
            g.add_edge(src_q, dst_q, **edge_attrs)

        return g
