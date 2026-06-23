"""
Renderpass data structures for Hugo page generation.

Defines Node, Frame, Device, RpResultData and related classes for deserializing renderpass analysis results.
"""


from dataclasses import dataclass, field
from typing import Any, List, Dict, Optional, Union

@dataclass
class Edge:
    """Represents an edge in the renderpass graph.

    Attributes:
        src_node (int): Source node index.
        src_frame (int): Source frame index.
        dst_node (int): Destination node index.
        dst_frame (int): Destination frame index.
        src_is_read (bool): Source read flag.
        src_is_write (bool): Source write flag.
        dst_is_read (bool): Destination read flag.
        dst_is_write (bool): Destination write flag.
        src_stage (int): Source pipeline stage mask.
        src_access (int): Source access mask.
        dst_stage (int): Destination pipeline stage mask.
        dst_access (int): Destination access mask.
        resource (str): Resource identifier.
        layer (int): Image array layer index.
        mip_level (int): Image mip level.
        has_buffer_range (bool): Whether buffer range is specified.
        buffer_offset (Optional[int]): Buffer byte offset.
        buffer_size (Optional[int]): Buffer byte size.
    """
    # Basic: 4 fields
    src_node: int
    src_frame: int
    dst_node: int
    dst_frame: int
    
    # Access types: 4 fields
    src_is_read: bool
    src_is_write: bool
    dst_is_read: bool
    dst_is_write: bool
    
    # Synchronization: 4 fields
    src_stage: int      # Vulkan VK_PIPELINE_STAGE_* mask
    src_access: int     # Vulkan VK_ACCESS_* mask
    dst_stage: int
    dst_access: int
    
    # Resource: 3 fields
    resource: str
    layer: int
    mip_level: int
    
    # Buffer range: 3 fields
    has_buffer_range: bool
    buffer_offset: Optional[int] = None
    buffer_size: Optional[int] = None
    
@dataclass
class BarrierValidationResult:
    """Result of barrier validation for a single edge.

    Attributes:
        edge_index (int): Index of the edge.
        valid (bool): Whether synchronization is valid.
        implicit (bool): Whether synchronization is implicit.
        reason (Optional[str]): Optional reason for invalidation.
        covering_node (Optional[int]): Optional barrier node index.
    """
    edge_index: int
    valid: bool
    implicit: bool
    reason: Optional[str] = None
    covering_node: Optional[int] = None

@dataclass
class ImageCreateInfo:
    """Image creation information.

    Attributes:
        format (str): Image format.
        resolution (str): Image resolution.
        usage (str): Image usage.
    """
    format: str
    resolution: str
    usage: str
 
    def __str__(self):
        return f"format: {self.format}\nresolution: {self.resolution}\nusage: {self.usage}"

@dataclass
class BufferCreateInfo:
    """Buffer creation information.

    Attributes:
        size (int): Buffer size.
        usage (str): Buffer usage.
    """
    size: int
    usage: str

    def __str__(self):
        return f"size: {self.size}\nusage: {self.usage}"

@dataclass
class AsBufferCreateInfo:
    """Acceleration-structure buffer creation information.

    Attributes:
        buffer (str): Buffer identifier.
        offset (int): Buffer offset.
        size (int): Buffer size.
        as_type (str): Acceleration structure type.
    """
    buffer: str
    offset: int
    size: int
    as_type: str

    def __str__(self):
        return f"buffer: {self.buffer}\noffset: {self.offset}\nsize: {self.size}\nas_type: {self.as_type}"

@dataclass
class TensorCreateInfo:
    """ARM tensor creation information.

    Attributes:
        format (str): Tensor element format.
        dimension_count (int): Number of tensor dimensions.
        dimensions (List[int]): Tensor dimension extents.
        strides (List[int]): Tensor stride values in bytes.
        tiling (Optional[str]): Tensor tiling mode.
        usage (Optional[str]): Tensor usage flags.
        size (int): Total tensor size in bytes.
    """
    format: Optional[str] = None
    dimension_count: Optional[int] = None
    dimensions: List[int] = field(default_factory=list)
    strides: List[int] = field(default_factory=list)
    tiling: Optional[str] = None
    usage: Optional[str] = None
    size: Optional[int] = None

    def __str__(self):
        dimensions = " × ".join(str(d) for d in self.dimensions) if self.dimensions else "N/A"
        if self.strides:
            strides = ", ".join(str(s) for s in self.strides)
        elif self.tiling == "VK_TENSOR_TILING_OPTIMAL_ARM":
            strides = "N/A (optimal tiling: pStrides is NULL)"
        elif self.tiling == "VK_TENSOR_TILING_LINEAR_ARM":
            strides = "N/A (linear packed strides are implementation-chosen)"
        else:
            strides = "N/A"
        return "\n".join([
            f"format: {self.format or 'N/A'}",
            f"dimension_count: {self.dimension_count if self.dimension_count is not None else 'N/A'}",
            f"dimensions: {dimensions}",
            f"strides: {strides}",
            f"tiling: {self.tiling or 'N/A'}",
            f"usage: {self.usage or 'N/A'}",
            f"size: {self.size if self.size is not None else 'N/A'}",
        ])

@dataclass
class ResourceInfo:
    """Resource information for a node.

    Attributes:
        uid (str): Resource unique id.
        type (str): Resource type.
        create_info: Creation information object.
    """
    uid: str
    type: str
    create_info: Union[ImageCreateInfo, BufferCreateInfo, AsBufferCreateInfo, TensorCreateInfo]


def normalize_resource_type(resource_type: Any) -> str:
    if isinstance(resource_type, dict):
        return resource_type.get("type", "")
    return resource_type or ""


@dataclass
class DescriptorSetResources:
    """Descriptor set binding resources.

    Attributes:
        set (int): Descriptor set index.
        binding (int): Binding index.
        resources (List[ResourceInfo]): Resources at this binding.
        descriptor_type (Optional[str]): Vulkan descriptor type at this binding.
    """
    set: int
    binding: int
    resources: List[ResourceInfo]
    descriptor_type: Optional[str] = None

@dataclass
class TriggerFuncInfo:
    """Information about a draw/dispatch trigger function.

    Attributes:
        func_name (str): Function name.
        gid (int): Global id.
        pipeline (str): Pipeline identifier.
        stage_resources (Dict[str, List[DescriptorSetResources]]): Stage resources.
        push_constants (Dict[str, List[Dict[str, Any]]]): Per-stage push constants.
    """
    func_name: str
    gid: int
    pipeline: str
    stage_resources: Dict[str, List[DescriptorSetResources]]
    push_constants: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

@dataclass
class ImageRenderInfo:
    """Image attachment render information.

    Attributes:
        aspect (Optional[str]): Image aspect.
        attachment_id (Optional[int]): Attachment id.
        stencil_load_op (Optional[str]): Depth/stencil load op.
        stencil_store_op (Optional[str]): Depth/stencil store op.
        format (Optional[str]): Image format.
        layer (Optional[int]): Image layer.
        layout (Optional[str]): Image layout.
        load_op (Optional[str]): Load op.
        mip (Optional[int]): Mip level.
        store_op (Optional[str]): Store op.
        clear_value (Optional[dict]): Clear value when load_op or stencil_load_op is CLEAR.
            Color attachments: {"color": [r, g, b, a]}.
            Depth/stencil attachments: {"depth": float, "stencil": int}.
    """
    aspect: Optional[str]
    attachment_id: Optional[int]
    stencil_load_op: Optional[str]
    stencil_store_op: Optional[str]
    format: Optional[str]
    layer: Optional[int]
    layout: Optional[str]
    load_op: Optional[str]
    mip: Optional[int]
    store_op: Optional[str]
    clear_value: Optional[dict] = None

@dataclass
class GraphicsPassOutputInfo:
    """Graphics pass output information.

    Attributes:
        draw_call_count (int): Number of draw calls.
        render_target_infos (Dict[str, List[ImageRenderInfo]]): Render target infos.
        resolution (str): Output resolution.
    """
    draw_call_count: int
    render_target_infos: Dict[str, List[ImageRenderInfo]]
    resolution: str

@dataclass
class GraphicsPassAdditionalInfo:
    """Additional information for a graphics pass.

    Attributes:
        output_info (GraphicsPassOutputInfo): Output info.
        trigger_func_infos (List[TriggerFuncInfo]): Trigger function infos.
    """
    output_info: GraphicsPassOutputInfo
    trigger_func_infos: List[TriggerFuncInfo]

@dataclass
class ComputePassAdditionalInfo:
    """Additional information for a compute pass.

    Attributes:
        trigger_func_info (TriggerFuncInfo): Trigger function info.
        is_indirect (bool): True when triggered by vkCmdDispatchIndirect.
        group_x (Optional[int]): Group size X. None for indirect dispatches.
        group_y (Optional[int]): Group size Y. None for indirect dispatches.
        group_z (Optional[int]): Group size Z. None for indirect dispatches.
        local_x (int): Local size X.
        local_y (int): Local size Y.
        local_z (int): Local size Z.
    """
    trigger_func_info: TriggerFuncInfo
    is_indirect: bool
    group_x: Optional[int]
    group_y: Optional[int]
    group_z: Optional[int]
    local_x: int
    local_y: int
    local_z: int

@dataclass
class OpticalFlowInfo:
    """Optical flow dispatch information from VK_ARM_data_graph_optical_flow.

    Attributes:
        dispatch_flags (int): VkDataGraphOpticalFlowExecuteFlagsARM dispatch flags.
        mean_flow_l1_norm_hint (int): Hint for mean optical flow L1 norm.
    """
    dispatch_flags: int = 0
    mean_flow_l1_norm_hint: int = 0

@dataclass
class DataGraphPassAdditionalInfo:
    """Additional information for a data graph (NGP) dispatch pass.

    Attributes:
        trigger_func_info (TriggerFuncInfo): Trigger function info containing tensor bindings
            under the VK_SHADER_STAGE_ALL key (data graph pipelines have no per-se shader stages).
        optical_flow (Optional[OpticalFlowInfo]): Optical flow info, present when this is an
            optical flow data graph dispatch.
    """
    trigger_func_info: TriggerFuncInfo
    optical_flow: Optional[OpticalFlowInfo] = None

@dataclass
class RayTracingPipelineAdditionalInfo:
    """Additional information for a ray tracing pipeline pass.

    Attributes:
        trigger_func_info (TriggerFuncInfo): Trigger function info.
    """
    trigger_func_info: TriggerFuncInfo

@dataclass
class PassInfo:
    """Pass detailed information extracted from extra_info.

    Attributes:
        id (str): Pass id.
        name (str): Pass name.
        pass_type (str): Pass type (graphics/compute/raytracing/transfer).
        dimensions (Optional[Dict[str, int]]): Dimensions for graphics passes.
        group_count (Optional[Dict[str, int]]): Compute group counts.
        draw_call_count (Optional[int]): Draw call count for graphics passes.
    """
    id: str
    name: str
    pass_type: str
    dimensions: Optional[Dict[str, int]] = None
    group_count: Optional[Dict[str, int]] = None
    draw_call_count: Optional[int] = None

@dataclass
class BarrierInfo:
    """Barrier synchronization information.

    Attributes:
        type (str): Barrier type.
        src_stage_mask (str): Source pipeline stage.
        dst_stage_mask (str): Destination pipeline stage.
        src_access_mask (str): Source access flags.
        dst_access_mask (str): Destination access flags.
        dependency_flags (int): Memory dependency flags.
        resource (Optional[str]): Resource id for non-global barriers.
        resource_type (Optional[str]): Resource type.
        old_layout (Optional[str]): Old image layout.
        new_layout (Optional[str]): New image layout.
        aspect_mask (Optional[str]): Image aspect flags.
        base_mip_level (Optional[int]): Base mip level.
        level_count (Optional[int]): Number of mip levels.
        base_array_layer (Optional[int]): Base array layer.
        layer_count (Optional[int]): Number of array layers.
        offset (Optional[int]): Buffer offset.
        size (Optional[int]): Buffer size.
    """
    type: str
    src_stage_mask: str
    dst_stage_mask: str
    src_access_mask: str
    dst_access_mask: str
    dependency_flags: int = 0
    resource: Optional[str] = None
    resource_type: Optional[str] = None
    # Image barrier fields
    old_layout: Optional[str] = None
    new_layout: Optional[str] = None
    aspect_mask: Optional[str] = None
    base_mip_level: Optional[int] = None
    level_count: Optional[int] = None
    base_array_layer: Optional[int] = None
    layer_count: Optional[int] = None
    # Buffer barrier fields
    offset: Optional[int] = None
    size: Optional[int] = None

@dataclass
class HostSyncInfo:
    """Host synchronization information.

    Attributes:
        scope (str): Synchronization scope.
        queue (Optional[str]): Optional queue identifier.
        fences (List[str]): Optional list of fence ids.
    """
    scope: str
    queue: Optional[str] = None
    fences: List[str] = field(default_factory=list)

@dataclass
class ExtraInfo:
    """Extra information for a node or pass.

    Attributes:
        compute_pass (Optional[ComputePassAdditionalInfo]): Compute pass info.
        graphics_pass (Optional[GraphicsPassAdditionalInfo]): Graphics pass info.
        transfer_buffer (Optional[None]): Transfer buffer info.
        rtp_pass (Optional[RayTracingPipelineAdditionalInfo]): Ray tracing pass info.
        data_graph_pass (Optional[DataGraphPassAdditionalInfo]): Data graph (NGP) pass info.
    """
    compute_pass: Optional[ComputePassAdditionalInfo]
    graphics_pass: Optional[GraphicsPassAdditionalInfo]
    transfer_buffer: Optional[None]
    rtp_pass: Optional[RayTracingPipelineAdditionalInfo]
    data_graph_pass: Optional[DataGraphPassAdditionalInfo] = field(default=None)

@dataclass
class ResourceEntry:
    """Normalized resource entry from rp_graph JSON."""

    type: str
    reasons: List[str] = field(default_factory=list)


def parse_resource_entry(resource_data: Union[str, Dict[str, Any], "ResourceEntry"]) -> ResourceEntry:
    """Normalize legacy and structured resource entries to ResourceEntry."""
    if isinstance(resource_data, ResourceEntry):
        return ResourceEntry(type=resource_data.type, reasons=list(resource_data.reasons))

    if isinstance(resource_data, str):
        return ResourceEntry(type=resource_data, reasons=[])

    if isinstance(resource_data, dict):
        reasons = resource_data.get("reasons", [])
        if not isinstance(reasons, list):
            reasons = []
        return ResourceEntry(
            type=str(resource_data.get("type", "")),
            reasons=[str(reason) for reason in reasons],
        )

    return ResourceEntry(type="", reasons=[])


def normalize_resource_map(resources: Optional[Dict[str, Any]]) -> Dict[str, ResourceEntry]:
    """Normalize a resource map to uid -> ResourceEntry."""
    return {
        str(uid): parse_resource_entry(resource_data)
        for uid, resource_data in (resources or {}).items()
    }


def get_resource_type(resource_data: Union[str, Dict[str, Any], ResourceEntry]) -> str:
    """Extract the resource type from either legacy or structured data."""
    return parse_resource_entry(resource_data).type


def get_resource_reasons(resource_data: Union[str, Dict[str, Any], ResourceEntry]) -> List[str]:
    """Extract the reason list from either legacy or structured data."""
    return parse_resource_entry(resource_data).reasons


def format_resource_display(uid: str, resource_data: Union[str, Dict[str, Any], ResourceEntry]) -> str:
    """Format resource display as uid(reason1, reason2) when reasons exist."""
    reasons = get_resource_reasons(resource_data)
    if not reasons:
        return str(uid)
    return f"{uid}({', '.join(reasons)})"


@dataclass
class Node:
    """Represents a renderpass node (draw/dispatch).

    Attributes:
        index (int): Node index.
        flags (str): Node flags.
        begin_gid (int): Begin global id.
        end_gid (int): End global id.
        command_buffer (str): Command buffer id.
        cmd_buf_begin_id (int): Command buffer begin id.
        cmd_buf_pass_id (int): Command buffer pass id.
        input_resource (Dict[str, ResourceEntry]): Input resources.
        output_resource (Dict[str, ResourceEntry]): Output resources.
        input_render_accesss (Dict[str, Dict]): Input render access info.
        output_render_accesss (Dict[str, Dict]): Output render access info.
        extra_info (ExtraInfo): Extra info.
        pipelines (Dict[str, Dict[str, List[str]]]): Pipeline information.
        predecessors (Dict[str, List[Dict[str, int]]]): Predecessor nodes.
        successors (Dict[str, List[Dict[str, int]]]): Successor nodes.
        renderpass (str): Renderpass id.
        api_ordered_pass_id (Optional[int]): API ordered pass id.
        submission (Optional[int]): Submission index pointing to Frame.submissions.
        barrier_infos (Optional[List[BarrierInfo]]): Barrier infos.
        host_sync_info (Optional[HostSyncInfo]): Host sync info.
    """
    index: int
    flags: str
    begin_gid: int
    end_gid: int
    command_buffer: str
    cmd_buf_begin_id: int
    cmd_buf_pass_id: int
    input_resource: Dict[str, ResourceEntry]
    output_resource: Dict[str, ResourceEntry]
    input_render_accesss: Dict[str, Dict] = field(default_factory=dict)
    output_render_accesss: Dict[str, Dict] = field(default_factory=dict)
    extra_info: ExtraInfo = None
    pipelines: Dict[str, Dict[str, List[str]]] = field(default_factory=dict)
    predecessors: Dict[str, List[Dict[str, int]]] = field(default_factory=dict)
    successors: Dict[str, List[Dict[str, int]]] = field(default_factory=dict)
    renderpass: str = ""
    api_ordered_pass_id: Optional[int] = None
    submission: Optional[int] = None
    barrier_infos: Optional[List[BarrierInfo]] = None
    host_sync_info: Optional[HostSyncInfo] = None

@dataclass
class Submission:
    """Represents a queue submission in the renderpass analysis.

    Attributes:
        cmd_buffer_count (int): Number of command buffers submitted.
        fence (str): Fence uid.
        gid (int): Global id for submission.
        id (int): Submission id.
        order (int): Submission order.
        queue (str): Queue uid.
    """
    cmd_buffer_count: int
    fence: str
    gid: int
    id: int
    order: int
    queue: str
@dataclass
class Frame:
    """Represents a frame in the renderpass analysis.

    Attributes:
        edges (List[Edge]): Frame edges.
        nodes (List[Node]): Frame nodes.
        submissions (List[Submission]): Queue submissions for this frame.
        barrier_validation (List[BarrierValidationResult]): Barrier validation results.
        id (int): Frame id.
    """
    edges: List[Edge]
    nodes: List[Node]
    submissions: List[Submission]
    barrier_validation: List[BarrierValidationResult]
    id: int

@dataclass
class Device:
    """Represents a device in the renderpass analysis.

    Attributes:
        frames (List[Frame]): Device frames.
        warning_storage_images (List[str]): Warning storage images.
    """
    frames: List[Frame]
    warning_storage_images: List[str]

@dataclass
class RpResultData:
    """Root data structure for renderpass analysis results.

    Attributes:
        devices (Dict[str, Device]): Devices in the analysis.
        instance (str): Instance name.
    """
    devices: Dict[str, Device]
    instance: str

def parse_json_to_dataclass(json_data):
    
    def parse_edge(data):
        """
        Parses JSON edge data into 18-field Edge object.
        
        Converts JSON edge representation with all 18 fields:
        - Basic positioning (4): src/dst_node, src/dst_frame
        - Access types (4): src/dst_is_read, src/dst_is_write (from C++ flags)
        - Synchronization (4): src/dst_stage, src/dst_access (Vulkan masks)
        - Resource info (3): resource (str), layer, mip_level
        - Buffer range (3): has_buffer_range, buffer_offset (opt), buffer_size (opt)
        
        Args:
            data (dict): JSON edge data with all 18 fields
            
        Returns:
            Edge: 18-field Edge object
        """
        return Edge(
            # Basic positioning: 4 fields
            src_node=data['src_node'],
            src_frame=data['src_frame'],
            dst_node=data['dst_node'],
            dst_frame=data['dst_frame'],
            
            # Access types: 4 fields (from C++ edge.src_read/write, etc.)
            src_is_read=data.get('src_is_read', False),
            src_is_write=data.get('src_is_write', False),
            dst_is_read=data.get('dst_is_read', False),
            dst_is_write=data.get('dst_is_write', False),
            
            # Synchronization: 4 fields (Vulkan masks)
            src_stage=data.get('src_stage', 0),
            src_access=data.get('src_access', 0),
            dst_stage=data.get('dst_stage', 0),
            dst_access=data.get('dst_access', 0),
            
            # Resource info: 3 fields
            # Evolved: resource from List[str] (old) to str (new - one resource per edge)
            resource=data.get('resource', ''),
            layer=data.get('layer', 0),
            mip_level=data.get('mip_level', 0),
            
            # Buffer range: 3 fields (optional)
            has_buffer_range=data.get('has_buffer_range', False),
            buffer_offset=data.get('buffer_offset', None),
            buffer_size=data.get('buffer_size', None),
        )
    
    def parse_resource_info(data: Dict[str, Any]) -> ResourceInfo:
        create_info_classes = {
            'VulkanImage': ImageCreateInfo,
            'VulkanBuffer': BufferCreateInfo,
            'VulkanAccelerationStructure': AsBufferCreateInfo,
            'VulkanTensorARM': TensorCreateInfo,
        }

        create_info_class = create_info_classes.get(data['type'])
        create_info = create_info_class(**data['create_info']) if create_info_class else 'Unknown'

        return ResourceInfo(
            uid=data['uid'],
            type=data['type'],
            create_info=create_info
        )

    def parse_descriptor_binding(data: Dict[str, Any]) -> Dict[str, list]:
        return {
            stage_flag: [
                DescriptorSetResources(
                    set=binding_info['set'],
                    binding=binding_info['binding'],
                    resources=[parse_resource_info(res_info) for res_info in binding_info.get('resources', [])],
                    descriptor_type=binding_info.get('descriptor_type')
                )
                for binding_info in binding_infos
            ]
            for stage_flag, binding_infos in data.items()
        }

    def parse_pipeline_call_info(data):
        return TriggerFuncInfo(
            func_name=data['func_name'],
            gid=data['gid'],
            pipeline=data['pipeline'],
            stage_resources=parse_descriptor_binding(data.get('stage_resources', {})),
            push_constants=data.get('push_constants', {})
        )

    def parse_image_render_info(data):
        return ImageRenderInfo(
            aspect=data.get('aspect'),
            attachment_id=data.get('attachment_id'),
            stencil_load_op=data.get('stencil_load_op'),
            stencil_store_op=data.get('stencil_store_op'),
            format=data.get('format'),
            layer=data.get('layer'),
            layout=data.get('layout'),
            load_op=data.get('load_op'),
            mip=data.get('mip'),
            store_op=data.get('store_op'),
            clear_value=data.get('clear_value')
        )
    
    def parse_graphics_pass_additional_info(data):
        image_render_infos = data.get('image_render_infos', data.get('render_target_infos', {}))
        return GraphicsPassAdditionalInfo(
            output_info=GraphicsPassOutputInfo(
                draw_call_count=data.get('draw_call_count', 0),
                render_target_infos={k:[parse_image_render_info(info) for info in v] for k,v in image_render_infos.items()},
                resolution=data.get('resolution', ''),
            ),
            trigger_func_infos=[parse_pipeline_call_info(info) for info in data['trigger_func_infos']],
        )
    
    def parse_compute_pass_additional_info(data):
        return ComputePassAdditionalInfo(
            is_indirect=data.get('is_indirect', False),
            group_x=data.get('group_x'),  # None for indirect dispatches
            group_y=data.get('group_y'),
            group_z=data.get('group_z'),
            local_x=data['local_x'],
            local_y=data['local_y'],
            local_z=data['local_z'],
            trigger_func_info=parse_pipeline_call_info(data['trigger_func_info'])
        )
    
    def parse_raytracing_pass(data):
        return RayTracingPipelineAdditionalInfo(
            trigger_func_info=parse_pipeline_call_info(data['trigger_func_info'])
        )

    def parse_data_graph_pass_additional_info(data):
        of_data = data.get('optical_flow')
        optical_flow = OpticalFlowInfo(
            dispatch_flags=of_data.get('dispatch_flags', 0),
            mean_flow_l1_norm_hint=of_data.get('mean_flow_l1_norm_hint', 0),
        ) if of_data and isinstance(of_data, dict) else None
        return DataGraphPassAdditionalInfo(
            trigger_func_info=parse_pipeline_call_info(data['trigger_func_info']),
            optical_flow=optical_flow,
        )
    
    def parse_extra_info(data):
        return ExtraInfo(
            compute_pass=parse_compute_pass_additional_info(data['compute_pass']) if data.get('compute_pass') else None,
            graphics_pass=parse_graphics_pass_additional_info(data['graphics_pass']) if data.get('graphics_pass') else None,
            transfer_buffer=None,
            rtp_pass=parse_raytracing_pass(data['raytracing_pass']) if data.get('raytracing_pass') else None,
            data_graph_pass=parse_data_graph_pass_additional_info(data['data_graph_pass']) if data.get('data_graph_pass') else None,
        )
    
    def parse_node(data):
        """
        Parse node data with barrier and host sync information.
        
        Converts JSON node representation into Node dataclass with proper
        typing for barrier_infos and host_sync_info.
        
        Args:
            data (dict): JSON node data
            
        Returns:
            Node: Parsed Node object with all fields
        """
        def parse_barrier_info(bi_data):
            """Parse single barrier info."""
            return BarrierInfo(
                type=bi_data['type'],
                src_stage_mask=bi_data.get('src_stage_mask', ''),
                dst_stage_mask=bi_data.get('dst_stage_mask', ''),
                src_access_mask=bi_data.get('src_access_mask', ''),
                dst_access_mask=bi_data.get('dst_access_mask', ''),
                dependency_flags=bi_data.get('dependency_flags', 0),
                resource=bi_data.get('resource', None),
                resource_type=bi_data.get('resource_type', None),
                old_layout=bi_data.get('old_layout', None),
                new_layout=bi_data.get('new_layout', None),
                aspect_mask=bi_data.get('aspect_mask', None),
                base_mip_level=bi_data.get('base_mip_level', None),
                level_count=bi_data.get('level_count', None),
                base_array_layer=bi_data.get('base_array_layer', None),
                layer_count=bi_data.get('layer_count', None),
                offset=bi_data.get('offset', None),
                size=bi_data.get('size', None)
            )
        
        def parse_host_sync_info(hsi_data):
            """Parse host sync info."""
            return HostSyncInfo(
                scope=hsi_data['scope'],
                queue=hsi_data.get('queue', None),
                fences=hsi_data.get('fences', [])
            )
        
        # Parse barrier_infos if present
        barrier_infos = None
        if data.get('barrier_infos'):
            barrier_infos = [parse_barrier_info(bi) for bi in data['barrier_infos']]
        
        # Parse host_sync_info if present
        host_sync_info = None
        if data.get('host_sync_info'):
            host_sync_info = parse_host_sync_info(data['host_sync_info'])
        
        return Node(
            index=data['index'],
            flags=data['flags'],
            begin_gid=data['begin_gid'],
            end_gid=data['end_gid'],
            command_buffer=data['command_buffer'],
            cmd_buf_begin_id=data['cmd_buf_begin_id'],
            cmd_buf_pass_id=data['cmd_buf_pass_id'],
            input_resource=normalize_resource_map(data.get('input_resource')),
            output_resource=normalize_resource_map(data.get('output_resource')),
            input_render_accesss=data.get('input_render_accesss', {}),
            output_render_accesss=data.get('output_render_accesss', {}),
            extra_info=parse_extra_info(data['extra_info']),
            pipelines=data.get('pipelines', {}),
            predecessors=data.get('predecessors', {}),
            successors=data.get('successors', {}),
            renderpass=data.get('renderpass', ''),
            api_ordered_pass_id=data.get('api_ordered_pass_id', None),
            submission=data.get('submission', None),
            barrier_infos=barrier_infos,
            host_sync_info=host_sync_info
        )
    
    """
    Parses JSON data into renderpass data classes.

    Args:
        json_data (dict): JSON data to parse.

    Returns:
        RpResultData: Parsed renderpass result data.
    """
    def parse_frame(data):
        """
        Parse frame data with barrier validation results.
        
        Converts JSON frame representation including edges, nodes, and barrier
        validation results into Frame dataclass. Barrier validation results are
        parsed from data['barrier_validation']['results'].
        
        Args:
            data (dict): JSON frame data containing edges, nodes, and barrier_validation
            
        Returns:
            Frame: Parsed Frame object with all barrier validation results
        """
        def parse_barrier_validation_result(bv_data):
            """Parse single barrier validation result."""
            return BarrierValidationResult(
                edge_index=bv_data['edge_index'],
                valid=bv_data['valid'],
                implicit=bv_data['implicit'],
                reason=bv_data.get('reason', None),
                covering_node=bv_data.get('covering_node', None)
            )
        
        def parse_submission(sub_data):
            return Submission(
                cmd_buffer_count=sub_data.get('cmd_buffer_count', 0),
                fence=sub_data.get('fence', ''),
                gid=sub_data.get('gid', 0),
                id=sub_data.get('id', 0),
                order=sub_data.get('order', 0),
                queue=sub_data.get('queue', '')
            )

        barrier_results = []
        if 'barrier_validation' in data and 'results' in data['barrier_validation']:
            barrier_results = [
                parse_barrier_validation_result(bv) 
                for bv in data['barrier_validation']['results']
            ]
        
        return Frame(
            edges=[parse_edge(edge) for edge in data['edges']],
            nodes=[parse_node(node) for node in data['nodes']],
            submissions=[parse_submission(s) for s in data.get('submissions', [])],
            barrier_validation=barrier_results,
            id=data['id']
        )
    
    def parse_device(data):
        return Device(
            frames=[parse_frame(frame) for frame in data.get('frames', [])],
            warning_storage_images=data.get('warning_storage_images', [])
        )
    
    return RpResultData(
        devices={k:parse_device(v) for k,v in json_data.items() if k != 'instance'},
        instance=json_data.get('instance', '')
    )
