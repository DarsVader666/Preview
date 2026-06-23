import re
from typing import List
from file_ops.file_bundle import FileBundle
from plugin.core_analyzer import CoreAnalyzerFilePattern
from util.basic_utils import logger


class DebugMarkerParser():
    """
    Parses debug markers from debug marker json.
    """

    def __init__(self, file_bundle : FileBundle):
        """
        Initializes DebugMarkerParser.

        Args:
            file_bundle (FileBundle): File Bundle for data access.

        Returns:
            None
        """
        self.file_bundle = file_bundle
        self.json_data = None
        if file_bundle.has_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value):
            self.json_data = file_bundle.get_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value)[0] 
        # Lazy cache for region hierarchy per frame (excluding regions with end=None or missing begin/end)
        self._region_cache_built = False
        self._region_hierarchy = {}  # frame_idx -> list of region nodes
        self._uid_object_name = {}  # uid -> debug marker object name
    
    def has_debug_marker_data(self) -> bool:
        """Check if debug marker data is available.

        Returns:
            bool: True if debug marker data exists, False otherwise.
        """
        return self.json_data.content.get("objects", {}) and self.json_data.content.get("frames", {})
    
    def _build_object_name_cache(self):
        """Build a cache mapping of debug marker object UIDs to their names."""
        objects = self.json_data.content.get("objects", {})
        for uid, obj in objects.items():
            obj_name = obj.get("name")
            if obj_name:
                self._uid_object_name[uid] = obj_name

    def _build_region_cache(self):
        """Build a cached list of region nodes per frame.

        Each node structure:
            {
                'region_id': str,
                'name': str,
                'begin_gid': int,
                'end_gid': int,
                'children': [child_node, ...]
            }

        Rules:
            - Ignore regions where begin or end is None.
            - Ignore regions whose end object is None (open regions).
            - Ignore regions where begin_gid or end_gid not found.
            - Maintain tree using parent_region_id.
        """
        if self._region_cache_built:
            return
        frames = self.json_data.content.get("frames", {})
        for frame_idx, frame_entry in frames.items():
            items = frame_entry.get("items", [])
            # Collect valid regions first.
            region_map = {}
            for item in items:
                if item.get("type") != "region":
                    continue
                begin_obj = item.get("begin")
                end_obj = item.get("end")
                if not begin_obj or not end_obj:  # ignore open or missing
                    continue
                begin_gid = begin_obj.get("gid")
                end_gid = end_obj.get("gid")
                if begin_gid is None or end_gid is None:
                    continue
                region_id = item.get("region_id")
                if not region_id:
                    continue
                node = {
                    'region_id': region_id,
                    'name': item.get("name", "Unnamed Marker"),
                    'begin_gid': begin_gid,
                    'end_gid': end_gid,
                    'children': []
                }
                region_map[region_id] = node

            # Establish parent-child relations.
            roots = []
            for item in items:
                if item.get("type") != "region":
                    continue
                region_id = item.get("region_id")
                if region_id not in region_map:
                    continue  # filtered out
                parent_id = item.get("parent_region_id")
                if parent_id and parent_id in region_map:
                    region_map[parent_id]['children'].append(region_map[region_id])
                else:
                    # root if parent_region_id is None or parent not valid
                    roots.append(region_map[region_id])

            self._region_hierarchy[frame_idx] = roots
        self._region_cache_built = True

    def get_debug_marker_gids_to_name(self) -> dict:
        """Build a mapping of debug marker GID pairs to names.

        For each frame, we recursively traverse the marker tree starting from
        root items (those whose parent_region_id is None). Children are listed
        by id in the parent's "children" array. Region items contribute a key
        of (begin_gid, end_gid) -> name. If the region has no end (end is None)
        then the tuple will be (begin_gid, None). Insert items contribute a key
        of gid -> name.

        Returns:
            dict: Combined mapping across all frames containing:
                  { (begin_gid, end_gid): name } for regions and
                  { gid: name } for inserts.
        """
        result: dict = {}

        frames = self.json_data.content.get("frames", {})
        for frame_idx, frame_entry in frames.items():
            items = frame_entry.get("items", [])

            # Build id -> item map for quick lookup during recursion.
            id_map = {}
            for item in items:
                if item.get("type") == "region":
                    region_id = item.get("region_id")
                    if region_id:
                        id_map[region_id] = item
                elif item.get("type") == "insert":
                    insert_id = item.get("insert_id")
                    if insert_id:
                        id_map[insert_id] = item

            def _collect(item_id: str):
                """Recursive helper: collect item and its descendants."""
                item = id_map.get(item_id)
                if not item:
                    logger.warning(f"[WARN] Child item id '{item_id}' not found in frame {frame_idx}.")
                    return
                item_type = item.get("type")
                name = item.get("name", "Unnamed Marker")

                if item_type == "region":
                    begin_gid = item.get("begin", {}).get("gid") if item.get("begin") else None
                    end_obj = item.get("end")
                    end_gid = end_obj.get("gid") if end_obj else None
                    if begin_gid is None:
                        logger.warning(f"[WARN] Region '{item.get('region_id')}' missing begin gid in frame {frame_idx}.")
                    else:
                        key = (begin_gid, end_gid)
                        result[key] = name
                elif item_type == "insert":
                    gid = item.get("gid")
                    if gid is None:
                        logger.warning(f"[WARN] Insert '{item.get('insert_id')}' missing gid in frame {frame_idx}.")
                    else:
                        result[gid] = name

                # Recurse into children if any (only regions have children list per schema).
                for child_id in item.get("children", []):
                    _collect(child_id)

            # Identify roots: items whose parent_region_id is None.
            for item in items:
                if item.get("parent_region_id") is None:
                    root_id = item.get("region_id") if item.get("type") == "region" else item.get("insert_id")
                    if root_id:
                        _collect(root_id)

        return result

    def get_containing_region_hierarchy(self, begin_gid: int, end_gid: int) -> List[str]:
        """Return the hierarchy of region names that fully contain the given [begin_gid, end_gid] range.

        Containment rule:
            region.begin_gid <= begin_gid AND region.end_gid >= end_gid.
        Ignored:
            - Regions with missing begin/end.
            - Regions with end None (open regions).
            - Regions where begin/end gid is None.
        Behavior:
            - Inserts are ignored entirely.
            - If begin_gid > end_gid: raise ValueError.
            - If no region contains the range: return empty list.
            - Multiple nested levels returned from outer to inner (single path because input range represents a single pass).
            - If multiple sibling regions could contain the range (not expected per user statement), first matching path chosen.
        Caching:
            Uses a cached region hierarchy built once per parser instance.
        """
        if begin_gid > end_gid:
            raise ValueError(f"begin_gid {begin_gid} greater than end_gid {end_gid}")
        # Build cache if needed.
        self._build_region_cache()

        # Traverse frames to find path; earlier frame indices processed first.
        containing_path = []

        def _dfs(node, path):
            # Check containment
            if node['begin_gid'] <= begin_gid and node['end_gid'] >= end_gid:
                path.append(node['name'])
                # Try to go deeper; if no child further contains, final path is current.
                for child in node['children']:
                    if child['begin_gid'] <= begin_gid and child['end_gid'] >= end_gid:
                        _dfs(child, path)
                        break  # Only one path expected
                return True
            return False

        for frame_idx, roots in self._region_hierarchy.items():
            for root in roots:
                path = []
                if _dfs(root, path):
                    # Found a path; append to containing_path if empty (single pass scenario)
                    if not containing_path:
                        containing_path = path
                    # Since a pass belongs to a single region path, we can stop search.
                    if containing_path:
                        return containing_path
        return containing_path
    
    def get_frame_index_list(self) -> List[int]:
        """Get a list of frame indices available in the debug marker data.

        Returns:
            List[int]: List of frame indices.
        """
        frames = self.json_data.content.get("frames", {})
        return list(frames.keys())
    
    def get_marker_object_name_by_uid(self, uid) -> str:
        """Get the debug marker object name by its unique identifier.

        Args:
            uid: Unique identifier of the debug marker object.

        Returns:
            str: The name of the debug marker object, or None if not found.
        """
        if not uid:
            return None

        match = re.search(r"uid_\d+\s*\((.*?)\)", uid)
        if match:
            return match.group(1)
        else:
            return None