"""
Barrier Validation Filter for Lepus Service.

Provides filtering logic to separate fence/pipeline barrier issues
from likely false positives based on known patterns and runtime observations.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from report_generator.renderpass_data import (
    BarrierValidationResult,
    Edge,
    Frame,
    Node,
    RpResultData,
)


@dataclass
class FilteredValidationResult:
    """
    Represents a barrier validation result with filter information.
    
    Attributes:
        validation_result (BarrierValidationResult): Original validation result.
        edge (Edge): The edge associated with this validation.
        filter_reason (Optional[str]): Reason for likely false positive classification.
    """
    validation_result: BarrierValidationResult
    edge: Edge
    filter_reason: Optional[str] = None
    
    @property
    def is_filtered(self) -> bool:
        """Returns True if this result is considered a likely false positive."""
        return self.filter_reason is not None


class BarrierValidationFilter:
    """
    Filters barrier validation results to separate fence/pipeline barrier issues
    from likely false positives.
    
    Currently supports filtering for 'missing_or_insufficient_barrier' reason.
    Designed to be extensible for additional filtering rules.
    
    Attributes:
        rp_data (RpResultData): Parsed renderpass data.
        resource_type_map (Dict[str, str]): Map of resource UID to resource type.
    """
    
    # Only filter these specific reasons
    FILTERABLE_REASONS = ["missing_or_insufficient_barrier"]
    
    # Filter reason descriptions
    FILTER_REASON_BUFFER = "Buffer resource (Mali GPU implicit sync)"
    FILTER_REASON_COLOR_ATTACHMENT = "Image used as color attachment output"
    
    def __init__(self, rp_data: RpResultData, resource_type_map: Dict[str, str]):
        """
        Initialize BarrierValidationFilter.
        
        Args:
            rp_data (RpResultData): Parsed renderpass data.
            resource_type_map (Dict[str, str]): Map of resource UID to resource type.
        """
        self.rp_data = rp_data
        self.resource_type_map = resource_type_map
        self._node_cache: Dict[Tuple[int, int], Node] = self._build_node_cache()
        self._target_frames: Set[int] = self._collect_target_frames()
    
    def _build_node_cache(self) -> Dict[Tuple[int, int], Node]:
        """Build a cache mapping (frame_id, node_index) to Node for fast lookup."""
        cache = {}
        for device in self.rp_data.devices.values():
            for frame in device.frames:
                for node in frame.nodes:
                    cache[(frame.id, node.index)] = node
        return cache
    
    def _collect_target_frames(self) -> Set[int]:
        """Collect all frame IDs present in the analysis."""
        frames = set()
        for device in self.rp_data.devices.values():
            for frame in device.frames:
                frames.add(frame.id)
        return frames
    
    def _get_node(self, frame_id: int, node_index: int) -> Optional[Node]:
        """Get a node by frame ID and node index."""
        return self._node_cache.get((frame_id, node_index))
    
    def _is_buffer_resource(self, edge: Edge) -> bool:
        """Check if the edge's resource is a buffer."""
        resource_type = self.resource_type_map.get(edge.resource, "").lower()
        return resource_type == "buffer"
    
    def _is_color_attachment_in_node(self, resource_uid: str, node: Node) -> bool:
        """
        Check if a resource is used as a color attachment in a node.
        
        Args:
            resource_uid (str): The resource UID to check.
            node (Node): The node to check.
            
        Returns:
            bool: True if the resource is used as a color attachment.
        """
        if not node.extra_info or not node.extra_info.graphics_pass:
            return False
        
        graphics_pass = node.extra_info.graphics_pass
        output_info = getattr(graphics_pass, "output_info", None)
        if not output_info or not output_info.render_target_infos:
            return False
        
        if resource_uid not in output_info.render_target_infos:
            return False
        
        for render_info in output_info.render_target_infos[resource_uid]:
            if render_info.layout and "COLOR_ATTACHMENT" in render_info.layout:
                return True
        
        return False
    
    def _is_color_attachment_edge(self, edge: Edge) -> bool:
        """
        Check if an edge involves a color attachment resource.
        
        Checks both source and destination nodes (if within target frames).
        
        Args:
            edge (Edge): The edge to check.
            
        Returns:
            bool: True if the resource is a color attachment in either node.
        """
        resource_uid = edge.resource
        resource_type = self.resource_type_map.get(resource_uid, "").lower()
        
        # Only check images
        if resource_type != "image":
            return False
        
        # Check source node (if in target frames)
        if edge.src_frame in self._target_frames:
            src_node = self._get_node(edge.src_frame, edge.src_node)
            if src_node and self._is_color_attachment_in_node(resource_uid, src_node):
                return True
        
        # Check destination node (if in target frames)
        if edge.dst_frame in self._target_frames:
            dst_node = self._get_node(edge.dst_frame, edge.dst_node)
            if dst_node and self._is_color_attachment_in_node(resource_uid, dst_node):
                return True
        
        return False
    
    def get_filter_reason(
        self,
        validation_result: BarrierValidationResult,
        edge: Edge
    ) -> Optional[str]:
        """
        Determines if a validation result is likely a false positive and why.
        
        Args:
            validation_result (BarrierValidationResult): The validation result.
            edge (Edge): The edge associated with this validation.
            
        Returns:
            Optional[str]: Filter reason if likely false positive, None otherwise.
        """
        # Only filter specific reasons
        if validation_result.reason not in self.FILTERABLE_REASONS:
            return None
        
        # Rule 1: Buffer resources
        if self._is_buffer_resource(edge):
            return self.FILTER_REASON_BUFFER
        
        # Rule 2: Color attachment output
        if self._is_color_attachment_edge(edge):
            return self.FILTER_REASON_COLOR_ATTACHMENT
        
        return None
    
    def is_likely_false_positive(
        self,
        validation_result: BarrierValidationResult,
        edge: Edge
    ) -> bool:
        """
        Determines if a validation result is likely a false positive.
        
        Args:
            validation_result (BarrierValidationResult): The validation result.
            edge (Edge): The edge associated with this validation.
            
        Returns:
            bool: True if the result should be filtered as likely false positive.
        """
        return self.get_filter_reason(validation_result, edge) is not None
    
    def get_filtered_results(
        self,
        frame_data: Frame
    ) -> Tuple[List[FilteredValidationResult], List[FilteredValidationResult]]:
        """
        Separates validation results into confirmed issues and likely false positives.
        
        Args:
            frame_data (Frame): The frame data to process.
            
        Returns:
            Tuple containing:
                - List of confirmed issues (FilteredValidationResult with filter_reason=None)
                - List of likely false positives (FilteredValidationResult with filter_reason set)
        """
        confirmed = []
        filtered = []
        
        for val in frame_data.barrier_validation:
            if not val.valid:
                edge = frame_data.edges[val.edge_index]
                filter_reason = self.get_filter_reason(val, edge)
                
                result = FilteredValidationResult(
                    validation_result=val,
                    edge=edge,
                    filter_reason=filter_reason
                )
                
                if filter_reason:
                    filtered.append(result)
                else:
                    confirmed.append(result)
        
        return confirmed, filtered
    
    def is_edge_filtered(self, edge_index: int, frame_data: Frame) -> bool:
        """
        Check if an edge's validation failure should be filtered.
        
        Used by graph_generator to determine edge styling.
        
        Args:
            edge_index (int): Index of the edge.
            frame_data (Frame): The frame data.
            
        Returns:
            bool: True if the edge's validation failure should be filtered.
        """
        # Find the validation result for this edge
        for val in frame_data.barrier_validation:
            if val.edge_index == edge_index and not val.valid:
                edge = frame_data.edges[edge_index]
                return self.is_likely_false_positive(val, edge)
        return False
