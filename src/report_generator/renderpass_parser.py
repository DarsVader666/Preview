"""
Renderpass result parser for Hugo page generation.

Provides RpResultDataParser and related classes for querying renderpass analysis data.
"""
import re
from collections import defaultdict
import hashlib
import json
from typing import Any, List, Dict, Optional, Set, Tuple
from dataclasses import dataclass, field
import os
from report_generator.renderpass_data import *
from report_generator.barrier_filter import BarrierValidationFilter, FilteredValidationResult
from file_ops.graph_generator import FlagInfo
from file_ops.file_bundle import *
from file_ops.file import *
from plugin.core_analyzer import *
from plugin.image_snapshot import *

GRAPHICS_PATTERN_TEMPLATE = r"frame_{frame_id}_pass_id_{api_ordered_pass_id}_graphics_pass_attachment_{index}_{format}(?:_D|_S)?_mip_{mip}_layer_{layer}_res_(\d+x\d+)\.ppm"
COMPUTE_RTP_PATTERN_TEMPLATE = r"frame_{frame}_pass_id_{pid}_{ptype}_storage_image_(\d+)_(\w+)_mip_(\d+)_layer_(\d+)_res_(\d+x\d+)\.ppm"


def _snapshot_file_sort_key(file_path: str) -> Tuple:
    basename = os.path.basename(file_path)
    parts = re.split(r"(\d+)", basename)
    return tuple(int(part) if part.isdigit() else part.lower() for part in parts)

# Helper kept for possible trigger function link generation, implementing confirmed rules
def get_trigger_func_link(renderpass_link: str, trigger_func_name: str, same_draw_count: int = 0) -> str:
    if not trigger_func_name:
        return renderpass_link
    s = trigger_func_name.strip().lower()
    m = re.match(r'^([a-z0-9_]+)\(([^)]*)\)$', s.replace(' ', ''))
    if m:
        func = m.group(1)
        raw_params = m.group(2)
        if not raw_params:
            anchor = f'#{func}'
        else:
            params = [p for p in raw_params.split(',') if p]
            anchor = '#' + func + params[0] + ''.join(['-' + p for p in params[1:]])
    else:
        func = re.sub(r'[^a-z0-9_]+', '', s)
        anchor = f'#{func}' if func else ''
    
    if anchor and same_draw_count > 0:
        anchor = f'{anchor}-{same_draw_count}'
    
    return renderpass_link + anchor if anchor else renderpass_link

@dataclass
class ShaderEntry:
    """
    Represents a shader entry in the renderpass result.

    Attributes:
        paths (Dict[str, str]): Maps file extension (e.g. ".vert", ".rgen") to absolute file path.
        md5 (Optional[str]): MD5 hash of the .spv file.
        spv_path (Optional[str]): Absolute path to the shader binary, when present.
    """
    paths: Dict[str, str] = field(default_factory=dict)
    md5: Optional[str] = None
    spv_path: Optional[str] = None

    @property
    def path(self) -> Optional[str]:
        """Returns the first shader path, or None if no paths exist."""
        return next(iter(self.paths.values()), None) if self.paths else None

class BarrierValidationInfo:
    """
    Wrapper for barrier validation results.
    
    Provides query interface and statistical properties over a collection of
    BarrierValidationResult objects for a single frame.
    
    Attributes:
        results (List[BarrierValidationResult]): Validation results for edges in frame.
    """
    def __init__(self, results: List[BarrierValidationResult]):
        """
        Initialize BarrierValidationInfo.
        
        Args:
            results (List[BarrierValidationResult]): Barrier validation results from frame.
        """
        self.results = results
    
    @property
    def total_edges(self) -> int:
        """Total number of edges in validation results.
        
        Returns:
            int: Total edge count.
        """
        return len(self.results)
    
    @property
    def valid_count(self) -> int:
        """Number of edges with valid synchronization.
        
        Returns:
            int: Count of valid edges.
        """
        return sum(1 for r in self.results if r.valid)
    
    @property
    def invalid_edges(self) -> List[int]:
        """List of edge indices failing validation.
        
        Returns:
            List[int]: Edge indices where valid=False.
        """
        return [r.edge_index for r in self.results if not r.valid]
    
    @property
    def implicit_sync_edges(self) -> List[int]:
        """List of edge indices with implicit synchronization.
        
        Returns:
            List[int]: Edge indices where implicit=True.
        """
        return [r.edge_index for r in self.results if r.implicit]


class RpResultDataParser():
    """
    Parses and provides access to renderpass analysis results.

    Attributes:
        file_bundle (FileBundle): File Bundle for data access.
        data (RpResultData): Parsed renderpass data.
        target_frames (List[int]): List of frame IDs.
        _nodes (Dict[Tuple[int, int], Node]): Node lookup table.
        _shaders (Dict[str, ShaderEntry]): Shader lookup table.
        _snapshots (Dict[Tuple[int, int], Any]): Snapshot lookup table.
        _flag_info (Dict[Tuple[int, int], Tuple[str, str]]): Flag info lookup table.
        _padding_node_index (Dict[Tuple[int, int], str]): Node padding index lookup table.

    Methods:
        get_node(frame_id, node_index): Get a specific node.
        get_nodes(frame_id): Get all nodes in a frame.
        get_shader_path(uid): Get shader file path by UID.
        get_shader_md5(uid): Get shader MD5 hash by UID.
        get_snapshots(frame_id, node_index, hdl_index): Get snapshot files for a node.
        get_pass_name(frame_id, node_index): Get pass name for a node.
        get_pass_color(frame_id, node_index): Get pass color for a node.
        get_node_padding_index(frame_id, node_index): Get padding index for a node.
    """
    def __init__(self, file_bundle : FileBundle, ai: bool = False):
        """
        Initializes RpResultDataParser.

        Args:
            file_bundle (FileBundle): File Bundle for data access.

        Returns:
            None
        """
        self.file_bundle = file_bundle
        if file_bundle.has_files(CoreAnalyzerFilePattern.RP_GRAPH.value):
            self.json_data = file_bundle.get_files(CoreAnalyzerFilePattern.RP_GRAPH.value)[0] 
        else:
            logger.error(f"[ERROR] Rp graph json can not be found in directory {self.file_bundle.get_bundle_entry().absolute_path}")
            exit(1)
        self.data = parse_json_to_dataclass(self.json_data.content)
        self.issue_detector_parser = IssueDetectorParser(self.data)
        if ai:
            self.issue_detector_parser = IssueDetectorParserAI(
                rp_json_path=self.json_data.absolute_path
            )
        else:
            # Use the original IssueDetectorParser if AI is not enabled
            self.issue_detector_parser = IssueDetectorParser(
                rp_data=self.data
            )

        self.target_frames = [frame.id for device in self.data.devices.values() for frame in device.frames]

        # Map the node data to a dictionary with (frame_id, node_index) as key
        self._nodes = self._map_nodes()

        # Store the md5 and path of shaders with uid as key
        self._shaders = self._map_shaders()

        # Collect snapshots for each node
        self._snapshots = self._map_snapshots()

        # Map node flags to pass name and color
        self._flag_info = self._map_node_flags()

        # Map node padding index
        self._padding_node_index = self._map_padding_node_index()

        # Build an ordered list of trigger/pass occurrences and a (frame,node,gid,occ)->link map.
        self._ordered_trigger_gids, self._trigger_func_to_link = self._map_trigger_func_to_link()

        # Map api ordered pass ID to node index
        self._api_ordered_pass_id_to_node_id = self._map_api_ordered_pass_id_to_node_id()

        # Build solid adjacency (direct edges) for each node, including cross-frame edges
        self._solid_pre, self._solid_suc = self._map_solid_neighbors()

        # Build a resource->type map for quick access type inference
        self.resource_type_map = self._map_resource_type()

        # Initialize barrier filter in issue detector with resource_type_map
        self.issue_detector_parser.init_barrier_filter(self.resource_type_map)

        # Cache for submission->pass counts, keyed by frame_id
        self._submission_pass_count_cache: Dict[int, Dict[int, int]] = {}

    def get_node(self, frame_id: int, node_index: int) -> Optional[Node]:
        """
        Gets a specific node by frame and node index.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.

        Returns:
            Optional[Node]: Node object or None if not found.
        """
        return self._nodes.get((frame_id, node_index))
    
    def get_nodes(self, frame_id: int) -> List[Node]:
        """
        Gets all nodes in a frame.

        Args:
            frame_id (int): Frame ID.

        Returns:
            List[Node]: List of Node objects.
        """
        return [node for (fid, _), node in self._nodes.items() if fid == frame_id]

    def get_node_gids(self, frame_id: int, node_index: int) -> Tuple[int, int]:
        """
        Gets all GIDs associated with a node.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.

        Returns:
            Tuple[int, int]: Tuple of GIDs.
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return (0, 0)
        return (node.begin_gid, node.end_gid)

    def get_shader_path(self, uid: str) -> Optional[str]:
        """
        Gets shader file path by UID.

        Args:
            uid (str): Shader UID.

        Returns:
            Optional[str]: Shader file path or None.
        """
        return self._get_shader_entry(uid).path
    
    def get_shader_md5(self, uid: str) -> Optional[str]:
        """
        Gets shader MD5 hash by UID.

        Args:
            uid (str): Shader UID.

        Returns:
            Optional[str]: MD5 hash or None.
        """
        return self._get_shader_entry(uid).md5

    def get_shader_paths(self, uid: str) -> Dict[str, str]:
        """
        Gets all shader file paths by UID, keyed by extension.

        Args:
            uid (str): Shader UID.

        Returns:
            Dict[str, str]: Maps extension (e.g. ".vert", ".rgen") to file path.
        """
        return self._get_shader_entry(uid).paths

    def get_shader_spv_path(self, uid: str) -> Optional[str]:
        return self._get_shader_entry(uid).spv_path

    @staticmethod
    def _normalize_shader_uid(uid: Optional[str]) -> Optional[str]:
        if uid is None:
            return None
        s = str(uid).strip()
        if not s:
            return s

        # rp_graph may embed debug marker text in shader uid, e.g.
        # "uid_4176 (Universal Render Pipeline/...)".
        # Shader files are named by the raw uid ("uid_4176").
        if " (" in s:
            s = s.split(" (", 1)[0].strip()
        elif "(" in s:
            s = s.split("(", 1)[0].strip()
        elif " " in s:
            s = s.split(" ", 1)[0].strip()

        return s

    def _get_shader_entry(self, uid: Optional[str]) -> ShaderEntry:
        if not uid:
            return ShaderEntry()

        entry = self._shaders.get(uid)
        if entry is not None:
            return entry

        normalized = self._normalize_shader_uid(uid)
        if normalized and normalized != uid:
            entry = self._shaders.get(normalized)
            if entry is not None:
                return entry

        return ShaderEntry()

    def get_snapshots(self, frame_id: int, node_index: int, hdl_index: Tuple[str, int] = None) -> List[str]:
        """
        Gets snapshot files for a node.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            hdl_index (Tuple[str, int], optional): Handle index for specific snapshot.

        Returns:
            List[str]: List of snapshot file paths.
        """
        key = (frame_id, node_index)
        if key not in self._snapshots:
            return []

        value = self._snapshots[key]
        if isinstance(value, dict):
            if hdl_index is not None:
                return sorted(value.get(hdl_index, []), key=_snapshot_file_sort_key)
            # Flatten all lists in the dict
            flattened_files = []
            for _, files in sorted(value.items(), key=lambda item: (item[0][1], item[0][0])):
                flattened_files.extend(sorted(files, key=_snapshot_file_sort_key))
            return flattened_files
        else:
            return sorted(value, key=_snapshot_file_sort_key)

    def get_pass_name(self, frame_id: int, node_index: int) -> str:
        """
        Gets pass name for a node.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.

        Returns:
            str: Pass name.
        """
        return self._flag_info[(frame_id, node_index)][0]
    
    def get_pass_color(self, frame_id: int, node_index: int) -> str:
        """
        Gets pass color for a node.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.

        Returns:
            str: Pass color.
        """
        return self._flag_info[(frame_id, node_index)][1]

    def get_node_padding_index(self, frame_id: int, node_index: int) -> str:
        """
        Gets padding index for a node.

        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.

        Returns:
            str: Padding index.
        """
        return self._padding_node_index.get((frame_id, node_index), str(node_index))
    
    def get_trigger_func_link(self, frame_id: int, node_index: int, gid: int, same_gid_index: Optional[int] = 0) -> Optional[str]:
        """
        Gets link URL for a specific node occurrence.
        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            gid (int): Render GID.
            same_gid_index (int, optional): Occurrence count for the same trigger func name.
                A sentinel value of -1 indicates a pass-level link (used for attachment/copy-only
                resource occurrences that don't have trigger func info). Defaults to 0.
    
        Returns:
            Optional[str]: Link URL or None if not found.
        """
        link = self._trigger_func_to_link.get((frame_id, node_index, gid, same_gid_index))
        if not link:
            return None
        return link

    def get_frame(self, frame_id: int) -> Optional[Frame]:
        """
        Gets a Frame object by frame ID.
        
        Retrieves the Frame object containing all Edges and Nodes for the specified frame.
        
        Args:
            frame_id (int): Frame ID to retrieve.
        
        Returns:
            Optional[Frame]: Frame object with edges list or None if frame not found.
        """
        for device in self.data.devices.values():
            for frame in device.frames:
                if frame.id == frame_id:
                    return frame
        return None
    
    def get_edges(self, frame_id: int) -> List[Edge]:
        """
        Gets all Edge objects for a specified frame.
        
        Args:
            frame_id (int): Frame ID to get edges from.
        
        Returns:
            List[Edge]: List of Edge objects (empty if frame not found).
        """
        frame = self.get_frame(frame_id)
        if frame:
            return frame.edges
        return []

    def get_submissions(self, frame_id: int) -> List[Submission]:
        """Gets all Submission objects for a specified frame.

        Args:
            frame_id (int): Frame ID to get submissions from.

        Returns:
            List[Submission]: List of submissions (empty if frame not found).
        """
        frame = self.get_frame(frame_id)
        if frame and getattr(frame, 'submissions', None) is not None:
            return frame.submissions
        return []

    def get_submission_pass_counts(self, frame_id: int) -> Dict[int, int]:
        """Returns mapping: submission_index -> number of passes (nodes) in that submission."""
        if frame_id in self._submission_pass_count_cache:
            return self._submission_pass_count_cache[frame_id]

        counts: Dict[int, int] = defaultdict(int)
        for node in self.get_nodes(frame_id):
            submission_index = getattr(node, 'submission', None)
            if submission_index is None:
                continue
            counts[int(submission_index)] += 1

        # Convert to normal dict for stability
        result = dict(counts)
        self._submission_pass_count_cache[frame_id] = result
        return result

    def get_submission_pass_count(self, frame_id: int, submission_index: int) -> int:
        """Gets pass count for a specific submission index (0 if not found)."""
        if submission_index is None:
            return 0
        return self.get_submission_pass_counts(frame_id).get(int(submission_index), 0)

    def get_submission(self, frame_id: int, submission_index: int) -> Optional[Submission]:
        """Gets a Submission by index in Frame.submissions."""
        submissions = self.get_submissions(frame_id)
        if submission_index is None:
            return None
        if submission_index < 0 or submission_index >= len(submissions):
            return None
        return submissions[submission_index]

    def get_node_submission(self, frame_id: int, node_index: int) -> Optional[Submission]:
        """Gets the Submission referenced by a Node.submission index."""
        node = self.get_node(frame_id, node_index)
        if not node:
            return None
        return self.get_submission(frame_id, getattr(node, 'submission', None))
    
    def get_barrier_validation_info(self, frame_id: int) -> Optional[BarrierValidationInfo]:
        """
        Gets barrier validation information summary for a frame.
        
        Alias for get_barrier_validation_results() with clearer semantics.
        Same functionality and return value.
        
        Args:
            frame_id (int): Frame ID.
        
        Returns:
            Optional[BarrierValidationInfo]: Validation info (None if not available).
        
        See get_barrier_validation_results() for detailed documentation.
        """
        try:
            frame = self.data.devices[next(iter(self.data.devices))].frames[frame_id]
            return BarrierValidationInfo(frame.barrier_validation)
        except (IndexError, KeyError):
            return None
    
    def get_solid_predecessors(self, frame_id: int, node_index: int, include_cross_frame: bool = True) -> Set[Tuple[int, int]]:
        """Nodes that current node depends on (incoming solid edges)."""
        key = (frame_id, node_index)
        pres = set(self._solid_pre.get(key, set()))
        if not include_cross_frame:
            pres = {p for p in pres if p[0] == frame_id}
        return pres

    def get_solid_successors(self, frame_id: int, node_index: int, include_cross_frame: bool = True) -> Set[Tuple[int, int]]:
        """Nodes that depend on current node (outgoing solid edges)."""
        key = (frame_id, node_index)
        sucs = set(self._solid_suc.get(key, set()))
        if not include_cross_frame:
            sucs = {s for s in sucs if s[0] == frame_id}
        return sucs

    def get_solid_neighbors(self, frame_id: int, node_index: int, include_cross_frame: bool = True) -> Tuple[Set[Tuple[int,int]], Set[Tuple[int,int]]]:
        """Convenience: returns (predecessors, successors)."""
        return (
            self.get_solid_predecessors(frame_id, node_index, include_cross_frame),
            self.get_solid_successors(frame_id, node_index, include_cross_frame)
        )

    def get_node_id_by_api_ordered_pass_id(self, frame_id: int, api_ordered_pass_id: int) -> Optional[int]:
        """
        Gets node index by API ordered pass ID.

        Args:
            frame_id (int): Frame ID.
            api_ordered_pass_id (int): API ordered pass ID.

        Returns:
            Optional[int]: Node index or None if not found.
        """
        return self._api_ordered_pass_id_to_node_id.get((frame_id, api_ordered_pass_id), None)

    def _map_nodes(self) -> Dict[Tuple[int, int], Node]:
        nodes = {} 
        for device in self.data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    nodes[(frame.id, node.index)] = node
        return nodes

    def _map_shaders(self) -> Dict[str, ShaderEntry]:
        shader_map = {}
        if not self.file_bundle.has_files(CoreAnalyzerFilePattern.SHADER.value):
            return shader_map

        uid_to_files = {}
        for f in [file.absolute_path for file in self.file_bundle.get_files(CoreAnalyzerFilePattern.SHADER.value)]:
            base = os.path.basename(f)
            uid, ext = os.path.splitext(base)
            uid_to_files.setdefault(uid, []).append((ext, f))

        for uid, files in uid_to_files.items():
            entry = ShaderEntry()
            for ext, f in files:
                if ext == '.spv':
                    entry.spv_path = f
                    hash_md5 = hashlib.md5()
                    with open(f, "rb") as file_obj:
                        for chunk in iter(lambda: file_obj.read(4096), b""):
                            hash_md5.update(chunk)
                    entry.md5 = hash_md5.hexdigest()
                else:
                    entry.paths[ext] = f
            shader_map[uid] = entry

        return shader_map
    
    def _map_snapshots(self):
        snapshots = {}
        if self.file_bundle.has_files(ImageSnapshotFilePattern.PPM_SNAPSHOT.value):
            ppm_files = [file.absolute_path for file in self.file_bundle.get_files(ImageSnapshotFilePattern.PPM_SNAPSHOT.value)]
            graphics_snapshots = self._collect_graphics_pass_snapshots(ppm_files)
            compute_snapshots = self._collect_compute_and_rtp_pass_snapshots(ppm_files, "compute_pass")
            raytracing_snapshots = self._collect_compute_and_rtp_pass_snapshots(ppm_files, "raytracing_pass")
            data_graph_snapshots = self._collect_compute_and_rtp_pass_snapshots(ppm_files, "data_graph_pass")

            for mapping in (graphics_snapshots, compute_snapshots, raytracing_snapshots, data_graph_snapshots):
                for node_pos, snapshot_files in mapping.items():
                    snapshots[node_pos] = snapshot_files

        return snapshots

    def _collect_graphics_pass_snapshots(self, snapshot_files: List[str]):
        graphics_snapshots = defaultdict(lambda: defaultdict(list))
        for (frame_idx, node_idx), node_data in self._nodes.items():
            if 'graphics_pipeline' not in node_data.flags:
                continue
            extra_info = node_data.extra_info
            img_render_infos = extra_info.graphics_pass.output_info.render_target_infos
            for hdl, descs in img_render_infos.items():
                for i, desc in enumerate(descs):
                    pattern = GRAPHICS_PATTERN_TEMPLATE.format(
                        frame_id=frame_idx,
                        api_ordered_pass_id=node_data.api_ordered_pass_id,
                        index=desc.attachment_id,
                        format=desc.format,
                        mip=desc.mip,
                        layer=desc.layer
                    )
                    regex = re.compile(pattern)
                    for snapshot_file in snapshot_files:
                        basename = os.path.basename(snapshot_file)
                        if regex.match(basename):
                            graphics_snapshots[(frame_idx, node_idx)][(hdl, i)].append(snapshot_file)
        return graphics_snapshots
    
    def _collect_compute_and_rtp_pass_snapshots(self, snapshot_files: List[str], pass_type: str):
        snapshots = defaultdict(list)
        pass_type_flags = {
            "compute_pass": "compute_pipeline",
            "raytracing_pass": "ray_tracing_pipeline",
            "data_graph_pass": "data_graph_dispatch",
        }
        expected_flag = pass_type_flags[pass_type]
        for (frame_idx, node_idx), node_data in self._nodes.items():
            if expected_flag not in node_data.flags:
                continue
        
            regex = re.compile(COMPUTE_RTP_PATTERN_TEMPLATE.format(
                frame=frame_idx,
                pid=node_data.api_ordered_pass_id,
                ptype=pass_type
            ))

            for fname in snapshot_files:
                basename = os.path.basename(fname)
                m = regex.match(basename)
                if not m:
                    continue
                snapshots[(frame_idx, node_idx)].append(fname)

        return snapshots

    def _map_node_flags(self) -> Dict[Tuple[int, int], Tuple[str, str]]:
        flag_info = {}
        flag_count = defaultdict(lambda: defaultdict(int))  # Reset for each new frame

        for (frame_id, node_index), node in self._nodes.items():
            flags = [flag.strip() for flag in node.flags.split("|")]
            pass_name = "|".join([FlagInfo.get_flag_info(flag)[0] for flag in flags])
            color = FlagInfo.get_flag_info(flags[0])[1]

            pass_name_with_count = f"{pass_name} {flag_count[frame_id][pass_name]}"
            flag_count[frame_id][pass_name] += 1

            flag_info[(frame_id, node_index)] = (pass_name_with_count, color)

        return flag_info

    def _map_padding_node_index(self) -> dict:
        mapping = {}
        nodes = list(self._nodes.keys())
        total_nodes = len(nodes)
        pad_width = max(2, len(str(total_nodes)))
        for (frame_id, node_index) in nodes:
            mapping[(frame_id, node_index)] = str(node_index).zfill(pad_width)
        return mapping

    def _map_api_ordered_pass_id_to_node_id(self) -> dict:
        mapping = {}
        for (frame_id, node_index), node in self._nodes.items():
            mapping[(frame_id, node.api_ordered_pass_id)] = node_index
        return mapping
    
    def _map_trigger_func_to_link(self) -> dict:
        """Build ordered trigger/pass occurrences and their Hugo links.

        This method intentionally does NOT track resources.

        Returns:
            ordered: List of (frame_id, node_index, gid, same_gid_index) in stable traversal order.
                same_gid_index is an occurrence counter for the same trigger func name.
                A sentinel value of -1 indicates a pass-level link (used for passes without
                trigger func info, and for the pass page itself).
            trigger_func_to_link: Mapping from (frame_id,node_index,gid,same_gid_index) -> url.
        """

        # NOTE: same_gid_index is used to disambiguate multiple occurrences under the same
        # trigger function name. We also reserve a sentinel value for pass-level links.
        PASS_LEVEL_INDEX = -1

        ordered: List[Tuple[int, int, int, int]] = []
        trigger_func_to_link: Dict[Tuple[int, int, int, int], str] = {}

        # Ensure stable traversal order: frame_id -> node_index -> trigger_func_infos order
        for (frame_id, node_index), node in sorted(self._nodes.items(), key=lambda kv: kv[0]):
            path_base = f"{CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.fill(['/', f'frame_{frame_id}/pass_{self.get_node_padding_index(frame_id, node_index)}'])}/"

            if node.extra_info.graphics_pass:
                same_draw_api_count = defaultdict(int)
                trigger_infos = node.extra_info.graphics_pass.trigger_func_infos or []

                # Link for the pass itself (used by attachment-only resources).
                trigger_func_to_link[(frame_id, node_index, node.end_gid, PASS_LEVEL_INDEX)] = path_base

                # Keep traversal order identical to trigger_func_infos order.
                ordered.append((frame_id, node_index, node.end_gid, PASS_LEVEL_INDEX))

                for trigger_func_info in trigger_infos:
                    same_gid_index = same_draw_api_count[trigger_func_info.func_name]
                    link = get_trigger_func_link(path_base, trigger_func_info.func_name, same_gid_index)
                    trigger_func_to_link[(frame_id, node_index, trigger_func_info.gid, same_gid_index)] = link
                    same_draw_api_count[trigger_func_info.func_name] += 1
                    ordered.append((frame_id, node_index, trigger_func_info.gid, same_gid_index))

            elif node.extra_info.compute_pass:
                trigger_func_info = getattr(node.extra_info.compute_pass, 'trigger_func_info', None)
                if not trigger_func_info:
                    # Defensive: some compute passes may not carry trigger func info.
                    trigger_func_to_link[(frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX)] = path_base
                    ordered.append((frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX))
                    continue

                link = get_trigger_func_link(path_base, trigger_func_info.func_name)
                trigger_func_to_link[(frame_id, node_index, trigger_func_info.gid, 0)] = link
                ordered.append((frame_id, node_index, trigger_func_info.gid, 0))

            elif node.extra_info.rtp_pass:
                trigger_func_info = getattr(node.extra_info.rtp_pass, 'trigger_func_info', None)
                if not trigger_func_info:
                    trigger_func_to_link[(frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX)] = path_base
                    ordered.append((frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX))
                    continue

                link = get_trigger_func_link(path_base, trigger_func_info.func_name)
                trigger_func_to_link[(frame_id, node_index, trigger_func_info.gid, 0)] = link
                ordered.append((frame_id, node_index, trigger_func_info.gid, 0))

            elif node.extra_info.data_graph_pass:
                trigger_func_info = getattr(node.extra_info.data_graph_pass, 'trigger_func_info', None)
                if not trigger_func_info:
                    trigger_func_to_link[(frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX)] = path_base
                    ordered.append((frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX))
                    continue

                link = get_trigger_func_link(path_base, trigger_func_info.func_name)
                trigger_func_to_link[(frame_id, node_index, trigger_func_info.gid, 0)] = link
                ordered.append((frame_id, node_index, trigger_func_info.gid, 0))
            
            else:
                # This branch means other pass nodes without trigger function info, such as copy pass, as build pass, etc.
                trigger_func_to_link[(frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX)] = path_base
                ordered.append((frame_id, node_index, node.begin_gid, PASS_LEVEL_INDEX))

        return ordered, trigger_func_to_link
    
    NodeKey = Tuple[int, int]   # (frame_id, node_index)
    def _map_solid_neighbors(self) -> Tuple[Dict[NodeKey, Set[NodeKey]], Dict[NodeKey, Set[NodeKey]]]:
        """
        Build direct (solid) dependency neighbors for every node using raw edges in rp_graph.json.

        Returns:
            solid_pre:  (dst_frame, dst_node) -> set((src_frame, src_node))
            solid_suc:  (src_frame, src_node) -> set((dst_frame, dst_node))
        """
        solid_pre = defaultdict(set)
        solid_suc = defaultdict(set)

        # Iterate all frames in all devices
        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)
                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)


        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    # infer types from booleans (do NOT depend on graph_generator)
                    src_type = self.infer_access_type(edge.src_is_read, edge.src_is_write)
                    dst_type = self.infer_access_type(edge.dst_is_read, edge.dst_is_write)

                    # EXCLUDE dashed-by-definition edges: R->R
                    if src_type == "R" and dst_type == "R":
                        continue

                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)

                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)

        return solid_pre, solid_suc
    
    def get_validation_for_edge(self, frame_id: int, edge_index: int) -> Optional[BarrierValidationResult]:
        """
        Get validation result for a specific edge.
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[BarrierValidationResult]: Validation result if found, None otherwise.
        """
        try:
            frame = self.data.devices[next(iter(self.data.devices))].frames[frame_id]
            for result in frame.barrier_validation:
                if result.edge_index == edge_index:
                    return result
            return None
        except (IndexError, KeyError):
            return None
    
    def get_invalid_edges(self, frame_id: int) -> Optional[List[int]]:
        """
        Get list of invalid edge indices for a frame.
        
        Returns edge indices where valid=False (synchronization validation failed).
        
        Args:
            frame_id (int): Frame ID to query.
            
        Returns:
            Optional[List[int]]: Edge indices with failed validation, None if frame not found.
        """
        validation_info = self.get_barrier_validation_info(frame_id)
        return validation_info.invalid_edges if validation_info else None
    
    def get_covering_node(self, frame_id: int, edge_index: int) -> Optional[int]:
        """
        Get the covering node (barrier node) for a specific edge.
        
        The covering node is the barrier node that provides synchronization
        for this edge (if any).
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[int]: Node index of covering barrier node, None if not found or not covered.
        """
        validation_result = self.get_validation_for_edge(frame_id, edge_index)
        return validation_result.covering_node if validation_result else None

    @staticmethod
    def infer_access_type(is_read: bool, is_write: bool) -> str:
        """
        Infer access type from read/write flags.
        
        Maps read/write boolean pairs to string access types for graph visualization.
        
        Args:
            is_read (bool): Whether the access is a read operation.
            is_write (bool): Whether the access is a write operation.
            
        Returns:
            str: Access type - "R" (read), "W" (write), "RW" (read-write), "U" (unknown).
        """
        if is_read and is_write:
            return "RW"
        if is_write:
            return "W"
        if is_read:
            return "R"
        return "U"

    def infer_edge_types(self, edges: List[Edge]) -> List[Edge]:
        """
        Infer access types for all edges in a batch.
        
        Applies infer_access_type() to each edge's src and dst,
        setting src_type and dst_type fields for Phase 1-3 processing.
        
        Args:
            edges (List[Edge]): List of Edge objects to process.
            
        Returns:
            List[Edge]: Same edges with src_type and dst_type populated.
        """
        for edge in edges:
            edge.src_type = self.infer_access_type(
                edge.src_is_read, edge.src_is_write)
            edge.dst_type = self.infer_access_type(
                edge.dst_is_read, edge.dst_is_write)
        return edges

    def get_edges_raw(self, frame_id: int) -> List[Dict]:
        """
        Get raw edge dictionaries for a frame.
        
        Returns the underlying edge data in dictionary form without additional processing.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict]: List of raw edge dictionaries, empty if frame not found.
        """
        frame = self.get_frame(frame_id)
        if not frame:
            return []
        return [asdict(edge) if isinstance(edge, Edge) else edge for edge in frame.edges]

    def get_edge_count(self, frame_id: int) -> int:
        """
        Get edge count for a frame.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            int: Number of edges in the frame.
        """
        return len(self.get_edges_raw(frame_id))

    def extract_minimal_node_info(self, frame_id: int, node_index: int) -> Dict[str, Any]:
        """
        Extract minimal node info for graph rendering.
        
        Extracts only essential node information needed for graph visualization,
        reducing JSON size while preserving rendering requirements:
        - Node index and flags
        - Graphics pass resolution
        - Compute pass dimensions
        
        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            
        Returns:
            Dict[str, Any]: Minimal node dict with keys: index, flags, extra_info.
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return {}
        
        minimal_node = {
            "index": node.index,
            "flags": node.flags
        }
        
        minimal_extra = {}
        
        # Extract graphics pass resolution if available
        if node.extra_info and node.extra_info.graphics_pass:
            try:
                graphics_res = node.extra_info.graphics_pass.output_info.resolution
                minimal_extra["graphics_pass"] = {"resolution": graphics_res}
            except (AttributeError, TypeError):
                pass
        
        # Extract compute pass dimensions if available
        if node.extra_info and node.extra_info.compute_pass:
            try:
                cp = node.extra_info.compute_pass
                minimal_extra["compute_pass"] = {
                    "is_indirect": cp.is_indirect,
                    "group_x": cp.group_x,  # None for indirect dispatches
                    "group_y": cp.group_y,
                    "group_z": cp.group_z,
                    "local_x": cp.local_x,
                    "local_y": cp.local_y,
                    "local_z": cp.local_z,
                }
            except (AttributeError, TypeError):
                pass
        
        minimal_node["extra_info"] = minimal_extra
        return minimal_node

    def get_all_minimal_nodes_for_frame(self, frame_id: int) -> List[Dict[str, Any]]:
        """
        Get minimal info for all nodes in a frame.
        
        Batch operation to extract minimal node information for all nodes
        in a frame for efficient graph generation.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict[str, Any]]: List of minimal node dicts.
        """
        nodes = self.get_nodes(frame_id)
        return [self.extract_minimal_node_info(frame_id, node.index) for node in nodes]

    def get_node_barrier_info(self, frame_id: int, node_index: int) -> Optional[List[BarrierValidationResult]]:
        """
        Gets Barrier validation information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be barrier type)
            
        Returns:
            Optional[List[BarrierValidationResult]]: Barrier validation results
                                                     Returns None for non-barrier nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'barrier' not in node.flags or not node.barrier_infos:
            return None
        
        results = []
        for idx, barrier_info in enumerate(node.barrier_infos):
            result = BarrierValidationResult(
                edge_index=idx,
                type=barrier_info.get('type', ''),
                resource=barrier_info.get('resource', None),
                valid=barrier_info.get('valid', False),
                implicit=barrier_info.get('implicit', False),
                src_stage=barrier_info.get('src_stage_mask', ''),
                dst_stage=barrier_info.get('dst_stage_mask', ''),
                src_access=barrier_info.get('src_access_mask', ''),
                dst_access=barrier_info.get('dst_access_mask', ''),
                reason=barrier_info.get('reason', None)
            )
            results.append(result)
        
        return results

    def get_node_host_sync_info(self, frame_id: int, node_index: int) -> Optional[HostSyncInfo]:
        """
        Gets host synchronization information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be host_sync type)
            
        Returns:
            Optional[HostSyncInfo]: Host synchronization information
                                   Returns None for non-host_sync nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'host_sync' not in node.flags or not node.host_sync_info:
            return None
        
        sync_info = node.host_sync_info
        return HostSyncInfo(
            scope=sync_info.get('scope', ''),
            queue=sync_info.get('queue', None),
            fences=sync_info.get('fences', [])
        )

    def get_node_resource_access(self, frame_id: int, node_index: int) -> Dict[str, Dict]:
        """
        Gets input and output resource access information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index
            
        Returns:
            Dict: {
                'input': {
                    'resources': Dict[str, ResourceEntry], # input_resource
                    'access': Dict[str, Dict]             # input_render_accesss
                },
                'output': {
                    'resources': Dict[str, ResourceEntry], # output_resource
                    'access': Dict[str, Dict]             # output_render_accesss
                }
            }
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return None
        
        return {
            'input': {
                'resources': node.input_resource or {},
                'access': node.input_render_accesss or {}
            },
            'output': {
                'resources': node.output_resource or {},
                'access': node.output_render_accesss or {}
            }
        }
    
    def _map_resource_type(self) -> Dict[str, str]:
        resource_type_map = {}
        for device in self.data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    for res_hdl, res_entry in node.input_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
                    for res_hdl, res_entry in node.output_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
        return resource_type_map


    NodeKey = Tuple[int, int]   # (frame_id, node_index)
    def _map_solid_neighbors(self) -> Tuple[Dict[NodeKey, Set[NodeKey]], Dict[NodeKey, Set[NodeKey]]]:
        """
        Build direct (solid) dependency neighbors for every node using raw edges in rp_graph.json.

        Returns:
            solid_pre:  (dst_frame, dst_node) -> set((src_frame, src_node))
            solid_suc:  (src_frame, src_node) -> set((dst_frame, dst_node))
        """
        solid_pre = defaultdict(set)
        solid_suc = defaultdict(set)

        # Iterate all frames in all devices
        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)
                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)


        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    # infer types from booleans (do NOT depend on graph_generator)
                    src_type = self.infer_access_type(edge.src_is_read, edge.src_is_write)
                    dst_type = self.infer_access_type(edge.dst_is_read, edge.dst_is_write)

                    # EXCLUDE dashed-by-definition edges: R->R
                    if src_type == "R" and dst_type == "R":
                        continue

                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)

                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)

        return solid_pre, solid_suc
    
    def get_validation_for_edge(self, frame_id: int, edge_index: int) -> Optional[BarrierValidationResult]:
        """
        Get validation result for a specific edge.
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[BarrierValidationResult]: Validation result if found, None otherwise.
        """
        try:
            frame = self.data.devices[next(iter(self.data.devices))].frames[frame_id]
            for result in frame.barrier_validation:
                if result.edge_index == edge_index:
                    return result
            return None
        except (IndexError, KeyError):
            return None
    
    def get_invalid_edges(self, frame_id: int) -> Optional[List[int]]:
        """
        Get list of invalid edge indices for a frame.
        
        Returns edge indices where valid=False (synchronization validation failed).
        
        Args:
            frame_id (int): Frame ID to query.
            
        Returns:
            Optional[List[int]]: Edge indices with failed validation, None if frame not found.
        """
        validation_info = self.get_barrier_validation_info(frame_id)
        return validation_info.invalid_edges if validation_info else None
    
    def get_covering_node(self, frame_id: int, edge_index: int) -> Optional[int]:
        """
        Get the covering node (barrier node) for a specific edge.
        
        The covering node is the barrier node that provides synchronization
        for this edge (if any).
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[int]: Node index of covering barrier node, None if not found or not covered.
        """
        validation_result = self.get_validation_for_edge(frame_id, edge_index)
        return validation_result.covering_node if validation_result else None

    @staticmethod
    def infer_access_type(is_read: bool, is_write: bool) -> str:
        """
        Infer access type from read/write flags.
        
        Maps read/write boolean pairs to string access types for graph visualization.
        
        Args:
            is_read (bool): Whether the access is a read operation.
            is_write (bool): Whether the access is a write operation.
            
        Returns:
            str: Access type - "R" (read), "W" (write), "RW" (read-write), "U" (unknown).
        """
        if is_read and is_write:
            return "RW"
        if is_write:
            return "W"
        if is_read:
            return "R"
        return "U"

    def infer_edge_types(self, edges: List[Edge]) -> List[Edge]:
        """
        Infer access types for all edges in a batch.
        
        Applies infer_access_type() to each edge's src and dst,
        setting src_type and dst_type fields for Phase 1-3 processing.
        
        Args:
            edges (List[Edge]): List of Edge objects to process.
            
        Returns:
            List[Edge]: Same edges with src_type and dst_type populated.
        """
        for edge in edges:
            edge.src_type = self.infer_access_type(
                edge.src_is_read, edge.src_is_write)
            edge.dst_type = self.infer_access_type(
                edge.dst_is_read, edge.dst_is_write)
        return edges

    def get_edges_raw(self, frame_id: int) -> List[Dict]:
        """
        Get raw edge dictionaries for a frame.
        
        Returns the underlying edge data in dictionary form without additional processing.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict]: List of raw edge dictionaries, empty if frame not found.
        """
        frame = self.get_frame(frame_id)
        if not frame:
            return []
        return [asdict(edge) if isinstance(edge, Edge) else edge for edge in frame.edges]

    def get_edge_count(self, frame_id: int) -> int:
        """
        Get edge count for a frame.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            int: Number of edges in the frame.
        """
        return len(self.get_edges_raw(frame_id))

    def extract_minimal_node_info(self, frame_id: int, node_index: int) -> Dict[str, Any]:
        """
        Extract minimal node info for graph rendering.
        
        Extracts only essential node information needed for graph visualization,
        reducing JSON size while preserving rendering requirements:
        - Node index and flags
        - Graphics pass resolution
        - Compute pass dimensions
        
        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            
        Returns:
            Dict[str, Any]: Minimal node dict with keys: index, flags, extra_info.
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return {}
        
        minimal_node = {
            "index": node.index,
            "flags": node.flags
        }
        
        minimal_extra = {}
        
        # Extract graphics pass resolution if available
        if node.extra_info and node.extra_info.graphics_pass:
            try:
                graphics_res = node.extra_info.graphics_pass.output_info.resolution
                minimal_extra["graphics_pass"] = {"resolution": graphics_res}
            except (AttributeError, TypeError):
                pass
        
        # Extract compute pass dimensions if available
        if node.extra_info and node.extra_info.compute_pass:
            try:
                cp = node.extra_info.compute_pass
                minimal_extra["compute_pass"] = {
                    "is_indirect": cp.is_indirect,
                    "group_x": cp.group_x,  # None for indirect dispatches
                    "group_y": cp.group_y,
                    "group_z": cp.group_z,
                    "local_x": cp.local_x,
                    "local_y": cp.local_y,
                    "local_z": cp.local_z,
                }
            except (AttributeError, TypeError):
                pass
        
        minimal_node["extra_info"] = minimal_extra
        return minimal_node

    def get_all_minimal_nodes_for_frame(self, frame_id: int) -> List[Dict[str, Any]]:
        """
        Get minimal info for all nodes in a frame.
        
        Batch operation to extract minimal node information for all nodes
        in a frame for efficient graph generation.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict[str, Any]]: List of minimal node dicts.
        """
        nodes = self.get_nodes(frame_id)
        return [self.extract_minimal_node_info(frame_id, node.index) for node in nodes]

    def get_node_barrier_info(self, frame_id: int, node_index: int) -> Optional[List[BarrierValidationResult]]:
        """
        Gets Barrier validation information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be barrier type)
            
        Returns:
            Optional[List[BarrierValidationResult]]: Barrier validation results
                                                     Returns None for non-barrier nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'barrier' not in node.flags or not node.barrier_infos:
            return None
        
        results = []
        for idx, barrier_info in enumerate(node.barrier_infos):
            result = BarrierValidationResult(
                edge_index=idx,
                type=barrier_info.get('type', ''),
                resource=barrier_info.get('resource', None),
                valid=barrier_info.get('valid', False),
                implicit=barrier_info.get('implicit', False),
                src_stage=barrier_info.get('src_stage_mask', ''),
                dst_stage=barrier_info.get('dst_stage_mask', ''),
                src_access=barrier_info.get('src_access_mask', ''),
                dst_access=barrier_info.get('dst_access_mask', ''),
                reason=barrier_info.get('reason', None)
            )
            results.append(result)
        
        return results

    def get_node_host_sync_info(self, frame_id: int, node_index: int) -> Optional[HostSyncInfo]:
        """
        Gets host synchronization information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be host_sync type)
            
        Returns:
            Optional[HostSyncInfo]: Host synchronization information
                                   Returns None for non-host_sync nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'host_sync' not in node.flags or not node.host_sync_info:
            return None
        
        sync_info = node.host_sync_info
        return HostSyncInfo(
            scope=sync_info.get('scope', ''),
            queue=sync_info.get('queue', None),
            fences=sync_info.get('fences', [])
        )

    def get_node_resource_access(self, frame_id: int, node_index: int) -> Dict[str, Dict]:
        """
        Gets input and output resource access information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index
            
        Returns:
            Dict: {
                'input': {
                    'resources': Dict[str, ResourceEntry], # input_resource
                    'access': Dict[str, Dict]             # input_render_accesss
                },
                'output': {
                    'resources': Dict[str, ResourceEntry], # output_resource
                    'access': Dict[str, Dict]             # output_render_accesss
                }
            }
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return None
        
        return {
            'input': {
                'resources': node.input_resource or {},
                'access': node.input_render_accesss or {}
            },
            'output': {
                'resources': node.output_resource or {},
                'access': node.output_render_accesss or {}
            }
        }
    
    def _map_resource_type(self) -> Dict[str, str]:
        resource_type_map = {}
        for device in self.data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    for res_hdl, res_entry in node.input_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
                    for res_hdl, res_entry in node.output_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
        return resource_type_map

    NodeKey = Tuple[int, int]   # (frame_id, node_index)
    def _map_solid_neighbors(self) -> Tuple[Dict[NodeKey, Set[NodeKey]], Dict[NodeKey, Set[NodeKey]]]:
        """
        Build direct (solid) dependency neighbors for every node using raw edges in rp_graph.json.

        Returns:
            solid_pre:  (dst_frame, dst_node) -> set((src_frame, src_node))
            solid_suc:  (src_frame, src_node) -> set((dst_frame, dst_node))
        """
        solid_pre = defaultdict(set)
        solid_suc = defaultdict(set)

        # Iterate all frames in all devices
        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)
                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)


        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    # infer types from booleans (do NOT depend on graph_generator)
                    src_type = self.infer_access_type(edge.src_is_read, edge.src_is_write)
                    dst_type = self.infer_access_type(edge.dst_is_read, edge.dst_is_write)

                    # EXCLUDE dashed-by-definition edges: R->R
                    if src_type == "R" and dst_type == "R":
                        continue

                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)

                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)

        return solid_pre, solid_suc
    
    def get_validation_for_edge(self, frame_id: int, edge_index: int) -> Optional[BarrierValidationResult]:
        """
        Get validation result for a specific edge.
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[BarrierValidationResult]: Validation result if found, None otherwise.
        """
        try:
            frame = self.data.devices[next(iter(self.data.devices))].frames[frame_id]
            for result in frame.barrier_validation:
                if result.edge_index == edge_index:
                    return result
            return None
        except (IndexError, KeyError):
            return None
    
    def get_invalid_edges(self, frame_id: int) -> Optional[List[int]]:
        """
        Get list of invalid edge indices for a frame.
        
        Returns edge indices where valid=False (synchronization validation failed).
        
        Args:
            frame_id (int): Frame ID to query.
            
        Returns:
            Optional[List[int]]: Edge indices with failed validation, None if frame not found.
        """
        validation_info = self.get_barrier_validation_info(frame_id)
        return validation_info.invalid_edges if validation_info else None
    
    def get_covering_node(self, frame_id: int, edge_index: int) -> Optional[int]:
        """
        Get the covering node (barrier node) for a specific edge.
        
        The covering node is the barrier node that provides synchronization
        for this edge (if any).
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[int]: Node index of covering barrier node, None if not found or not covered.
        """
        validation_result = self.get_validation_for_edge(frame_id, edge_index)
        return validation_result.covering_node if validation_result else None

    @staticmethod
    def infer_access_type(is_read: bool, is_write: bool) -> str:
        """
        Infer access type from read/write flags.
        
        Maps read/write boolean pairs to string access types for graph visualization.
        
        Args:
            is_read (bool): Whether the access is a read operation.
            is_write (bool): Whether the access is a write operation.
            
        Returns:
            str: Access type - "R" (read), "W" (write), "RW" (read-write), "U" (unknown).
        """
        if is_read and is_write:
            return "RW"
        if is_write:
            return "W"
        if is_read:
            return "R"
        return "U"

    def infer_edge_types(self, edges: List[Edge]) -> List[Edge]:
        """
        Infer access types for all edges in a batch.
        
        Applies infer_access_type() to each edge's src and dst,
        setting src_type and dst_type fields for Phase 1-3 processing.
        
        Args:
            edges (List[Edge]): List of Edge objects to process.
            
        Returns:
            List[Edge]: Same edges with src_type and dst_type populated.
        """
        for edge in edges:
            edge.src_type = self.infer_access_type(
                edge.src_is_read, edge.src_is_write)
            edge.dst_type = self.infer_access_type(
                edge.dst_is_read, edge.dst_is_write)
        return edges

    def get_edges_raw(self, frame_id: int) -> List[Dict]:
        """
        Get raw edge dictionaries for a frame.
        
        Returns the underlying edge data in dictionary form without additional processing.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict]: List of raw edge dictionaries, empty if frame not found.
        """
        frame = self.get_frame(frame_id)
        if not frame:
            return []
        return [asdict(edge) if isinstance(edge, Edge) else edge for edge in frame.edges]

    def get_edge_count(self, frame_id: int) -> int:
        """
        Get edge count for a frame.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            int: Number of edges in the frame.
        """
        return len(self.get_edges_raw(frame_id))

    def extract_minimal_node_info(self, frame_id: int, node_index: int) -> Dict[str, Any]:
        """
        Extract minimal node info for graph rendering.
        
        Extracts only essential node information needed for graph visualization,
        reducing JSON size while preserving rendering requirements:
        - Node index and flags
        - Graphics pass resolution
        - Compute pass dimensions
        
        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            
        Returns:
            Dict[str, Any]: Minimal node dict with keys: index, flags, extra_info.
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return {}
        
        minimal_node = {
            "index": node.index,
            "flags": node.flags
        }
        
        minimal_extra = {}
        
        # Extract graphics pass resolution if available
        if node.extra_info and node.extra_info.graphics_pass:
            try:
                graphics_res = node.extra_info.graphics_pass.output_info.resolution
                minimal_extra["graphics_pass"] = {"resolution": graphics_res}
            except (AttributeError, TypeError):
                pass
        
        # Extract compute pass dimensions if available
        if node.extra_info and node.extra_info.compute_pass:
            try:
                cp = node.extra_info.compute_pass
                minimal_extra["compute_pass"] = {
                    "is_indirect": cp.is_indirect,
                    "group_x": cp.group_x,  # None for indirect dispatches
                    "group_y": cp.group_y,
                    "group_z": cp.group_z,
                    "local_x": cp.local_x,
                    "local_y": cp.local_y,
                    "local_z": cp.local_z,
                }
            except (AttributeError, TypeError):
                pass
        
        minimal_node["extra_info"] = minimal_extra
        return minimal_node

    def get_all_minimal_nodes_for_frame(self, frame_id: int) -> List[Dict[str, Any]]:
        """
        Get minimal info for all nodes in a frame.
        
        Batch operation to extract minimal node information for all nodes
        in a frame for efficient graph generation.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict[str, Any]]: List of minimal node dicts.
        """
        nodes = self.get_nodes(frame_id)
        return [self.extract_minimal_node_info(frame_id, node.index) for node in nodes]

    def get_node_barrier_info(self, frame_id: int, node_index: int) -> Optional[List[BarrierValidationResult]]:
        """
        Gets Barrier validation information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be barrier type)
            
        Returns:
            Optional[List[BarrierValidationResult]]: Barrier validation results
                                                     Returns None for non-barrier nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'barrier' not in node.flags or not node.barrier_infos:
            return None
        
        results = []
        for idx, barrier_info in enumerate(node.barrier_infos):
            result = BarrierValidationResult(
                edge_index=idx,
                type=barrier_info.get('type', ''),
                resource=barrier_info.get('resource', None),
                valid=barrier_info.get('valid', False),
                implicit=barrier_info.get('implicit', False),
                src_stage=barrier_info.get('src_stage_mask', ''),
                dst_stage=barrier_info.get('dst_stage_mask', ''),
                src_access=barrier_info.get('src_access_mask', ''),
                dst_access=barrier_info.get('dst_access_mask', ''),
                reason=barrier_info.get('reason', None)
            )
            results.append(result)
        
        return results

    def get_node_host_sync_info(self, frame_id: int, node_index: int) -> Optional[HostSyncInfo]:
        """
        Gets host synchronization information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be host_sync type)
            
        Returns:
            Optional[HostSyncInfo]: Host synchronization information
                                   Returns None for non-host_sync nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'host_sync' not in node.flags or not node.host_sync_info:
            return None
        
        sync_info = node.host_sync_info
        return HostSyncInfo(
            scope=sync_info.get('scope', ''),
            queue=sync_info.get('queue', None),
            fences=sync_info.get('fences', [])
        )

    def get_node_resource_access(self, frame_id: int, node_index: int) -> Dict[str, Dict]:
        """
        Gets input and output resource access information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index
            
        Returns:
            Dict: {
                'input': {
                    'resources': Dict[str, ResourceEntry], # input_resource
                    'access': Dict[str, Dict]             # input_render_accesss
                },
                'output': {
                    'resources': Dict[str, ResourceEntry], # output_resource
                    'access': Dict[str, Dict]             # output_render_accesss
                }
            }
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return None
        
        return {
            'input': {
                'resources': node.input_resource or {},
                'access': node.input_render_accesss or {}
            },
            'output': {
                'resources': node.output_resource or {},
                'access': node.output_render_accesss or {}
            }
        }
    
    def _map_resource_type(self) -> Dict[str, str]:
        resource_type_map = {}
        for device in self.data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    for res_hdl, res_entry in node.input_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
                    for res_hdl, res_entry in node.output_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
        return resource_type_map


    NodeKey = Tuple[int, int]   # (frame_id, node_index)
    def _map_solid_neighbors(self) -> Tuple[Dict[NodeKey, Set[NodeKey]], Dict[NodeKey, Set[NodeKey]]]:
        """
        Build direct (solid) dependency neighbors for every node using raw edges in rp_graph.json.

        Returns:
            solid_pre:  (dst_frame, dst_node) -> set((src_frame, src_node))
            solid_suc:  (src_frame, src_node) -> set((dst_frame, dst_node))
        """
        solid_pre = defaultdict(set)
        solid_suc = defaultdict(set)

        # Iterate all frames in all devices
        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)
                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)


        for device in self.data.devices.values():
            for frame in device.frames:
                for edge in frame.edges:
                    # infer types from booleans (do NOT depend on graph_generator)
                    src_type = self.infer_access_type(edge.src_is_read, edge.src_is_write)
                    dst_type = self.infer_access_type(edge.dst_is_read, edge.dst_is_write)

                    # EXCLUDE dashed-by-definition edges: R->R
                    if src_type == "R" and dst_type == "R":
                        continue

                    src = (edge.src_frame, edge.src_node)
                    dst = (edge.dst_frame, edge.dst_node)

                    solid_suc[src].add(dst)
                    solid_pre[dst].add(src)

        return solid_pre, solid_suc
    
    def get_validation_for_edge(self, frame_id: int, edge_index: int) -> Optional[BarrierValidationResult]:
        """
        Get validation result for a specific edge.
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[BarrierValidationResult]: Validation result if found, None otherwise.
        """
        try:
            frame = self.data.devices[next(iter(self.data.devices))].frames[frame_id]
            for result in frame.barrier_validation:
                if result.edge_index == edge_index:
                    return result
            return None
        except (IndexError, KeyError):
            return None
    
    def get_invalid_edges(self, frame_id: int) -> Optional[List[int]]:
        """
        Get list of invalid edge indices for a frame.
        
        Returns edge indices where valid=False (synchronization validation failed).
        
        Args:
            frame_id (int): Frame ID to query.
            
        Returns:
            Optional[List[int]]: Edge indices with failed validation, None if frame not found.
        """
        validation_info = self.get_barrier_validation_info(frame_id)
        return validation_info.invalid_edges if validation_info else None
    
    def get_covering_node(self, frame_id: int, edge_index: int) -> Optional[int]:
        """
        Get the covering node (barrier node) for a specific edge.
        
        The covering node is the barrier node that provides synchronization
        for this edge (if any).
        
        Args:
            frame_id (int): Frame ID.
            edge_index (int): Edge index in frame.
            
        Returns:
            Optional[int]: Node index of covering barrier node, None if not found or not covered.
        """
        validation_result = self.get_validation_for_edge(frame_id, edge_index)
        return validation_result.covering_node if validation_result else None

    @staticmethod
    def infer_access_type(is_read: bool, is_write: bool) -> str:
        """
        Infer access type from read/write flags.
        
        Maps read/write boolean pairs to string access types for graph visualization.
        
        Args:
            is_read (bool): Whether the access is a read operation.
            is_write (bool): Whether the access is a write operation.
            
        Returns:
            str: Access type - "R" (read), "W" (write), "RW" (read-write), "U" (unknown).
        """
        if is_read and is_write:
            return "RW"
        if is_write:
            return "W"
        if is_read:
            return "R"
        return "U"

    def infer_edge_types(self, edges: List[Edge]) -> List[Edge]:
        """
        Infer access types for all edges in a batch.
        
        Applies infer_access_type() to each edge's src and dst,
        setting src_type and dst_type fields for Phase 1-3 processing.
        
        Args:
            edges (List[Edge]): List of Edge objects to process.
            
        Returns:
            List[Edge]: Same edges with src_type and dst_type populated.
        """
        for edge in edges:
            edge.src_type = self.infer_access_type(
                edge.src_is_read, edge.src_is_write)
            edge.dst_type = self.infer_access_type(
                edge.dst_is_read, edge.dst_is_write)
        return edges

    def get_edges_raw(self, frame_id: int) -> List[Dict]:
        """
        Get raw edge dictionaries for a frame.
        
        Returns the underlying edge data in dictionary form without additional processing.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict]: List of raw edge dictionaries, empty if frame not found.
        """
        frame = self.get_frame(frame_id)
        if not frame:
            return []
        return [asdict(edge) if isinstance(edge, Edge) else edge for edge in frame.edges]

    def get_edge_count(self, frame_id: int) -> int:
        """
        Get edge count for a frame.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            int: Number of edges in the frame.
        """
        return len(self.get_edges_raw(frame_id))

    def extract_minimal_node_info(self, frame_id: int, node_index: int) -> Dict[str, Any]:
        """
        Extract minimal node info for graph rendering.
        
        Extracts only essential node information needed for graph visualization,
        reducing JSON size while preserving rendering requirements:
        - Node index and flags
        - Graphics pass resolution
        - Compute pass dimensions
        
        Args:
            frame_id (int): Frame ID.
            node_index (int): Node index.
            
        Returns:
            Dict[str, Any]: Minimal node dict with keys: index, flags, extra_info.
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return {}
        
        minimal_node = {
            "index": node.index,
            "flags": node.flags
        }
        
        minimal_extra = {}
        
        # Extract graphics pass resolution if available
        if node.extra_info and node.extra_info.graphics_pass:
            try:
                graphics_res = node.extra_info.graphics_pass.output_info.resolution
                minimal_extra["graphics_pass"] = {"resolution": graphics_res}
            except (AttributeError, TypeError):
                pass
        
        # Extract compute pass dimensions if available
        if node.extra_info and node.extra_info.compute_pass:
            try:
                cp = node.extra_info.compute_pass
                minimal_extra["compute_pass"] = {
                    "is_indirect": cp.is_indirect,
                    "group_x": cp.group_x,  # None for indirect dispatches
                    "group_y": cp.group_y,
                    "group_z": cp.group_z,
                    "local_x": cp.local_x,
                    "local_y": cp.local_y,
                    "local_z": cp.local_z,
                }
            except (AttributeError, TypeError):
                pass
        
        minimal_node["extra_info"] = minimal_extra
        return minimal_node

    def get_all_minimal_nodes_for_frame(self, frame_id: int) -> List[Dict[str, Any]]:
        """
        Get minimal info for all nodes in a frame.
        
        Batch operation to extract minimal node information for all nodes
        in a frame for efficient graph generation.
        
        Args:
            frame_id (int): Frame ID.
            
        Returns:
            List[Dict[str, Any]]: List of minimal node dicts.
        """
        nodes = self.get_nodes(frame_id)
        return [self.extract_minimal_node_info(frame_id, node.index) for node in nodes]

    def get_node_barrier_info(self, frame_id: int, node_index: int) -> Optional[List[BarrierValidationResult]]:
        """
        Gets Barrier validation information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be barrier type)
            
        Returns:
            Optional[List[BarrierValidationResult]]: Barrier validation results
                                                     Returns None for non-barrier nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'barrier' not in node.flags or not node.barrier_infos:
            return None
        
        results = []
        for idx, barrier_info in enumerate(node.barrier_infos):
            result = BarrierValidationResult(
                edge_index=idx,
                type=barrier_info.get('type', ''),
                resource=barrier_info.get('resource', None),
                valid=barrier_info.get('valid', False),
                implicit=barrier_info.get('implicit', False),
                src_stage=barrier_info.get('src_stage_mask', ''),
                dst_stage=barrier_info.get('dst_stage_mask', ''),
                src_access=barrier_info.get('src_access_mask', ''),
                dst_access=barrier_info.get('dst_access_mask', ''),
                reason=barrier_info.get('reason', None)
            )
            results.append(result)
        
        return results

    def get_node_host_sync_info(self, frame_id: int, node_index: int) -> Optional[HostSyncInfo]:
        """
        Gets host synchronization information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index (must be host_sync type)
            
        Returns:
            Optional[HostSyncInfo]: Host synchronization information
                                   Returns None for non-host_sync nodes
        """
        node = self.get_node(frame_id, node_index)
        if not node or 'host_sync' not in node.flags or not node.host_sync_info:
            return None
        
        sync_info = node.host_sync_info
        return HostSyncInfo(
            scope=sync_info.get('scope', ''),
            queue=sync_info.get('queue', None),
            fences=sync_info.get('fences', [])
        )

    def get_node_resource_access(self, frame_id: int, node_index: int) -> Dict[str, Dict]:
        """
        Gets input and output resource access information for a node.
        
        Args:
            frame_id (int): Frame ID
            node_index (int): Node index
            
        Returns:
            Dict: {
                'input': {
                    'resources': Dict[str, ResourceEntry], # input_resource
                    'access': Dict[str, Dict]             # input_render_accesss
                },
                'output': {
                    'resources': Dict[str, ResourceEntry], # output_resource
                    'access': Dict[str, Dict]             # output_render_accesss
                }
            }
        """
        node = self.get_node(frame_id, node_index)
        if not node:
            return None
        
        return {
            'input': {
                'resources': node.input_resource or {},
                'access': node.input_render_accesss or {}
            },
            'output': {
                'resources': node.output_resource or {},
                'access': node.output_render_accesss or {}
            }
        }
    
    def get_ordered_trigger_gids(self) -> List[Tuple[int, int, int, int]]:
        """Returns ordered trigger/pass occurrences.

        Each entry is (frame_id, node_index, gid, same_gid_index) in renderpass traversal order.
        same_gid_index == -1 represents a pass-level occurrence.
        """
        return list(self._ordered_trigger_gids or [])
    
    def _map_resource_type(self) -> Dict[str, str]:
        resource_type_map = {}
        for device in self.data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    for res_hdl, res_entry in node.input_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
                    for res_hdl, res_entry in node.output_resource.items():
                        resource_type_map[res_hdl] = get_resource_type(res_entry)
        return resource_type_map

class IssueDetectorParser:
    def __init__(self, rp_data: RpResultData, resource_type_map: Optional[Dict[str, str]] = None):
        self.rp_data = rp_data
        self.warning_storage_imgs = []
        self._barrier_filter: Optional[BarrierValidationFilter] = None

        self.has_barrier_validation = False
        for device_data in self.rp_data.devices.values():
            for img in device_data.warning_storage_images:
                self.warning_storage_imgs.append(img)

            self.has_barrier_validation = any(
                val.valid is True 
                for frame_data in device_data.frames
                for val in frame_data.barrier_validation
            ) 
            
        self.has_issue = bool(self.warning_storage_imgs) or self.has_barrier_validation

        self.node_index_to_issues = self._detect_warning_storage_images()
        self.node_sync_issues = self._collect_node_sync_issues()
        
        # Initialize barrier filter if resource_type_map is provided
        if resource_type_map is not None:
            self.init_barrier_filter(resource_type_map)
    
    def init_barrier_filter(self, resource_type_map: Dict[str, str]) -> None:
        """
        Initialize the barrier validation filter.
        
        Should be called after resource_type_map is available.
        
        Args:
            resource_type_map (Dict[str, str]): Map of resource UID to resource type.
        """
        self._barrier_filter = BarrierValidationFilter(self.rp_data, resource_type_map)
    
    @property
    def barrier_filter(self) -> Optional[BarrierValidationFilter]:
        """Get the barrier validation filter."""
        return self._barrier_filter
    
    def get_filtered_validation_results(
        self,
        frame_data: Frame
    ) -> Tuple[List[FilteredValidationResult], List[FilteredValidationResult]]:
        """
        Get filtered validation results for a frame.
        
        Args:
            frame_data (Frame): The frame data to process.
            
        Returns:
            Tuple containing:
                - List of confirmed issues
                - List of likely false positives
        """
        if self._barrier_filter is None:
            # No filter, return all invalid as confirmed
            confirmed = []
            for val in frame_data.barrier_validation:
                if not val.valid:
                    edge = frame_data.edges[val.edge_index]
                    confirmed.append(FilteredValidationResult(
                        validation_result=val,
                        edge=edge,
                        filter_reason=None
                    ))
            return confirmed, []
        
        return self._barrier_filter.get_filtered_results(frame_data)
   
    def get_frame_warning_image_pass_map(self, frame_data: Frame) -> Dict[str, List[int]]:
        uid_pass_map = defaultdict(list)
        for node_data in frame_data.nodes:
            for in_res in node_data.input_resource:
                uid_pass_map[in_res].append(node_data.index)
        
        warning_img_map = {img: uid_pass_map.get(img, []) for img in self.warning_storage_imgs}
        return warning_img_map

    def get_node_warning_images(self, node: Node) -> List[str]:
        if not self.has_issue:
            return []

        # Collect warning storage images
        img_res_hdls = [hdl for hdl, res_entry in node.input_resource.items() if get_resource_type(res_entry) == "image"]
        warning_storage_imgs = sorted(set(img_res_hdls) & set(self.warning_storage_imgs))
        return warning_storage_imgs
    
    def get_node_validation_issue(self, frame_id: int, node_index: int):
        issue = self.node_sync_issues.get((frame_id, node_index), "")
        if issue:
            issue = "\n".join(issue)
        return issue

    def get_node_warning_image_uids(self, node: Node) -> List[str]:
        """Return the list of warning storage image UIDs for a node."""
        return self.node_index_to_issues.get(node.index, [])

    def get_node_barrier_issues_structured(self, frame_id: int, node_index: int) -> List[Dict[str, Any]]:
        """Return structured barrier validation issues for a node.

        Each entry contains the edge fields needed for link generation.

        Returns:
            List of dicts with keys: src_frame, src_node, dst_frame, dst_node,
            edge_index, reason, resource.
        """
        issues_raw = self.node_sync_issues.get((frame_id, node_index), [])
        if not issues_raw:
            return []
        result = []
        for device_data in self.rp_data.devices.values():
            for frame_data in device_data.frames:
                if frame_data.id != frame_id:
                    continue
                for val in frame_data.barrier_validation:
                    if val.valid:
                        continue
                    edge = frame_data.edges[val.edge_index]
                    if node_index not in (edge.src_node, edge.dst_node):
                        continue
                    result.append({
                        "src_frame": edge.src_frame,
                        "src_node": edge.src_node,
                        "dst_frame": edge.dst_frame,
                        "dst_node": edge.dst_node,
                        "edge_index": val.edge_index,
                        "reason": val.reason,
                        "resource": edge.resource,
                    })
        return result

    def check_warning_storage_imgs(self, node_index) -> str:
        imgs = self.node_index_to_issues.get(node_index, [])
        if not imgs:
            return ""
        result = ["Images created with VK_IMAGE_USAGE_STORAGE_BIT flag but not stored in shader:"]
        result.extend(imgs)
        return "\n".join(result)

    def check_empty_pass(self, node_index):
        info = self.empty_pass_nodes.get(node_index, None)
        if info is None:
            return "No empty pass info found for this node."
        is_empty = info["is_empty"] if isinstance(info, dict) else info
        reasons = info["reasons"] if isinstance(info, dict) else []
        if is_empty:
            result = ["This graphics pass is EMPTY (can be removed)."]
        else:
            result = ["This graphics pass is NOT EMPTY."]
        if reasons:
            result.append("Reasons:")
            result.extend([f"  - {r}" for r in reasons])
        return "\n".join(result)

    def check_clear_store_pass(self, node_index):
        infos = self.clear_store_pass_nodes.get(node_index, [])
        if not infos:
            return "No LoadOp/StoreOp optimization recommendations found for this node."
        result = ["Attachments with LoadOp/StoreOp optimization potential:"]
        for info in infos:
            result.append(f"  - Attachment {info['attachment_uid']} (info_idx={info['info_idx']}): {info['optimize_hint']}")
        return "\n".join(result)

    def get_node_issue(self, frame_idx: int, node_data: Node) -> Dict[str, str]:
        """
        Returns a dictionary with issue type and description for the given node.
        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data object.
        Returns:
            Dict[str, str]: Dictionary with issue type and description.
        """
        if not self.has_issue:
            return None
        issues = {
            "warning_storage_images": self.check_warning_storage_imgs(node_data.index),
            "barrier_validation": self.get_node_validation_issue(frame_idx, node_data.index)
        }
        issue_summary = {k: v for k, v in issues.items() if v and v != "No issues detected."}
        if not issue_summary:
            return None
        return issue_summary

    def get_node_issue_summary(self, node_data: Node) -> str:
        """
        Returns a summary string of issues for the given node.
        Args:
            node_data (Node): Node data object.
        Returns:
            str: Summary of issues for the node.
        """
        if not self.has_issue:
            return "No issues detected for this node."

        issue_info = self.get_node_issue(node_data)
        if issue_info is None:
            return "No issues detected for this node."

        return "\n".join(
            f"{issue_type}: {description}"
            for issue_type, description in issue_info.items()
        )

    def get_issue_summary(self) -> str:
        if not self.has_issue:
            return "No issues detected."
        
        summary = []
        for device in self.rp_data.devices.values():
            for frame in device.frames:
                warning_imgs = self.get_frame_warning_image_pass_map(frame)
                if warning_imgs:
                    summary.append(f"Frame {frame.id} has warning storage images: {', '.join(warning_imgs.keys())}")
        return "\n".join(summary)

    def _collect_node_sync_issues(self):
        node_sync_issues = defaultdict(list)  # node_index -> [issue_str, ...]
        for device_data in self.rp_data.devices.values():
            for frame_data in device_data.frames:
                edges = frame_data.edges
                validation_results = frame_data.barrier_validation
                for result in validation_results:
                    if not result.valid:
                        edge = edges[result.edge_index]
                        issue_str = (
                            f"F{edge.src_frame}:Pass{edge.src_node} \u2192 F{edge.dst_frame}:Pass{edge.dst_node} "
                            f"(Edge {result.edge_index}): {result.reason}"
                        )
                        node_sync_issues[(edge.src_frame, edge.src_node)].append(issue_str)
                        node_sync_issues[(edge.dst_frame, edge.dst_node)].append(issue_str)
        return node_sync_issues

    def _detect_warning_storage_images(self):
        """
        Detects warning storage images in the renderpass data.
        Populates self.node_index_to_issues with node index to warning images mapping.
        """
        node_index_to_issues = defaultdict(list)  # node_index -> [img, ...]
        for device_data in self.rp_data.devices.values():
            for frame_data in device_data.frames:
                for node_data in frame_data.nodes:
                    warning_imgs = self.get_node_warning_images(node_data)
                    if warning_imgs:
                        node_index_to_issues[node_data.index].extend(warning_imgs)
        return node_index_to_issues

class IssueDetectorParserAI(IssueDetectorParser):
    """
    AI-enhanced issue detector parser for renderpass data.

    Inherits from IssueDetectorParser and provides additional AI-based analysis.
    """
    def __init__(self, rp_json_path : str = None):
        self.rp_json_path = rp_json_path

        # Load and parse the rp_data from JSON file
        with open(rp_json_path, 'r') as f:
            json_content = json.load(f)
        self.rp_data = parse_json_to_dataclass(json_content)
        
        # Initialize attributes from parent class
        self._barrier_filter: Optional[BarrierValidationFilter] = None
        self.has_barrier_validation = False
        
        # Initialize barrier validation flag from rp_data
        for device_data in self.rp_data.devices.values():
            self.has_barrier_validation = any(
                val.valid is True 
                for frame_data in device_data.frames
                for val in frame_data.barrier_validation
            )
            if self.has_barrier_validation:
                break
        
        # Collect node sync issues using parent class method
        self.node_sync_issues = self._collect_node_sync_issues()

        self.node_index_to_issues = defaultdict(list)  # node_index -> [img, ...]
        self.warning_storage_imgs = []
        self.empty_pass_nodes = dict()  # node_index -> bool

        ROOT_PATH = os.path.join(os.path.dirname(__file__), '..', '..')
        self.ai_prompt_path = os.path.join(ROOT_PATH, "AI/prompts")
        self.ai_script_path = os.path.join(ROOT_PATH, "AI/scripts")

        # Prepare all agent tasks as (script_path, json_path, result_path)
        tasks = [
            (
                os.path.join(self.ai_script_path, "warning.py"),
                self.rp_json_path,
                os.path.join(os.path.dirname(self.rp_json_path), "check_warning_storage_images.json")
            ),
            (
                os.path.join(self.ai_script_path, "empty_graphics_pass.py"),
                self.rp_json_path,
                os.path.join(os.path.dirname(self.rp_json_path), "check_empty_pass.json")
            ),
            (
                os.path.join(self.ai_script_path, "clear_store_pass_optimizer.py"),
                self.rp_json_path,
                os.path.join(os.path.dirname(self.rp_json_path), "check_clear_store_pass.json")
            )
        ]
        self.run_agent(
            os.path.join(self.ai_prompt_path, "run.prompt.md"),
            tasks
        )

        self.detect_warning_storage_images()
        self.detect_empty_pass()
        self.detect_clear_store_pass()

        self.has_issue = True if self.warning_storage_imgs or self.empty_pass_nodes else False

    def detect_clear_store_pass(self):
        result_path = os.path.join(os.path.dirname(self.rp_json_path), "check_clear_store_pass.json")
        timeout = 60
        interval = 0.5
        waited = 0
        self.clear_store_pass_nodes = dict()
        while not os.path.exists(result_path):
            time.sleep(interval)
            waited += interval
            if waited >= timeout:
                print(f"Timeout waiting for {result_path}")
                return
        try:
            with open(result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data:
                node_index = item.get("node_index")
                attachment_uid = item.get("attachment_uid")
                info_idx = item.get("info_idx")
                optimize_hint = item.get("optimize_hint", "")
                self.clear_store_pass_nodes.setdefault(node_index, []).append({
                    "attachment_uid": attachment_uid,
                    "info_idx": info_idx,
                    "optimize_hint": optimize_hint
                })
        except Exception as e:
            print(f"Error parsing {result_path}: {e}")
        return

    def detect_empty_pass(self):
        result_path = os.path.join(os.path.dirname(self.rp_json_path), "check_empty_pass.json")
        timeout = 60
        interval = 0.5
        waited = 0
        while not os.path.exists(result_path):
            time.sleep(interval)
            waited += interval
            if waited >= timeout:
                print(f"Timeout waiting for {result_path}")
                return
        try:
            with open(result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data:
                node_index = item.get("node_index")
                is_empty = item.get("is_empty", False)
                reasons = item.get("reasons", [])
                self.empty_pass_nodes[node_index] = {
                    "is_empty": is_empty,
                    "reasons": reasons
                }
        except Exception as e:
            print(f"Error parsing {result_path}: {e}")
        return

    def detect_warning_storage_images(self):
        result_path = os.path.join(os.path.dirname(self.rp_json_path), "check_warning_storage_images.json")
        timeout = 60
        interval = 0.5
        waited = 0
        while not os.path.exists(result_path):
            time.sleep(interval)
            waited += interval
            if waited >= timeout:
                print(f"Timeout waiting for {result_path}")
                return
        try:
            with open(result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            img_set = set()
            for item in data:
                index = item.get("index")
                matched_input_resource = item.get("matched_input_resource", {})
                for img in matched_input_resource.keys():
                    self.node_index_to_issues[index].append(img)
                    img_set.add(img)
            self.warning_storage_imgs = list(img_set)
        except Exception as e:
            print(f"Error parsing {result_path}: {e}")
        return

    def get_instructions(self, prompt_path, tasks):
        # tasks: list of (script_path, json_path, result_path)
        instructions = [f"Run task{i+1}: script: {(script)}, input: {(json)}, output: {(result)}." for i, (script, json, result) in enumerate(tasks)]
        summary_instruction = "After running all tasks, generate a summary report with the detection results. Save the report in the same directory as the input JSON file. Always using 'echo' and '>' to save the report rather than calling file tool."
        return f"Follow instructions in [{os.path.basename(prompt_path)}]. " + " ".join(instructions) + "\n" + summary_instruction

    def run_agent(self, prompt_path, tasks):
        # tasks: list of (script_path, json_path, result_path)
        # For compatibility, pass the first script as argument, but all instructions are in -r
        first_script, first_json, first_result = tasks[0]
        return subprocess.run([
            "code", "chat", "-m", "agent", "-a", prompt_path,
            "-r", self.get_instructions(prompt_path, tasks)
        ])

    def get_issue_summary(self) -> str:
        if not self.rp_json_path:
            return None
        summary_path = os.path.join(os.path.dirname(self.rp_json_path), "detection_summary.txt")
        timeout = 60
        interval = 0.5
        waited = 0
        while not os.path.exists(summary_path):
            time.sleep(interval)
            waited += interval
            if waited >= timeout:
                print(f"Timeout waiting for {summary_path}")
                return None
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                content = f.read()
                return content.strip() if content else None
        except Exception as e:
            print(f"Error reading {summary_path}: {e}")
            return None

    def get_node_issue(self, frame_idx: int, node_data: Node) -> Dict[str, str]:
        """
        Returns a dictionary with issue type and description for the given node.
        Args:
            frame_idx (int): Frame index.
            node_data (Node): Node data object.
        Returns:
            Dict[str, str]: Dictionary with issue type and description.
        """
        if not self.has_issue:
            return None
        issues = {
            "warning_storage_images": self.check_warning_storage_imgs(node_data.index),
            "empty_pass": self.check_empty_pass(node_data.index),
            "clear_store_pass": self.check_clear_store_pass(node_data.index),
            "barrier_validation": self.get_node_validation_issue(frame_idx, node_data.index)
        }
        issue_summary = {k: v for k, v in issues.items() if v and v != "No issues detected."}
        if not issue_summary:
            return None
        return issue_summary
