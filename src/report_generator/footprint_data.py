"""
Resource footprint data structures for Hugo page generation.

Defines AsGroup, Build, AsHandle, Render and ResourceFootprintData for deserializing resource footprint analysis results.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

@dataclass
class FootprintSubmissionInfo:
    """Represents a queue submission that owns dynamic footprint entries.

    Attributes:
        submit_gid (int): Global ID of the vkQueueSubmit packet for this submission.
    """
    submit_gid: int

@dataclass
class AsGroup:
    """
    Represents an acceleration structure group.

    Attributes:
        buf_u_hdl (str): Buffer unique handle.
        builds (List[str]): List of build IDs.
        device_address (int): Device address.
        handles (List[str]): List of handle IDs.
        offset (int): Buffer offset.
        renders (List[str]): List of render IDs.
        size (int): Size in bytes.
    """
    buf_u_hdl: str
    builds: List[str]
    device_address: int
    handles: List[str]
    offset: int
    renders: List[str]
    size: int

@dataclass
class Build:
    """
    Represents a build operation for an acceleration structure.

    Attributes:
        as_group (str): Acceleration structure group ID.
        as_type (str): Acceleration structure type.
        as_u_hdl (str): Unique handle.
        frame_index (int): Frame index.
        gid (int): Global ID.
        mode (str): Build mode.
        primitive_count (int): Number of primitives.
        submission_id (int): Global submit order of the vkQueueSubmit that produced this row.
    """
    as_group: str
    as_type: str
    as_u_hdl: str
    frame_index: int
    gid: int
    mode: str
    primitive_count: int
    submission_id: int

@dataclass
class AsHandle:
    """
    Represents a handle for an acceleration structure.

    Attributes:
        as_group_id (str): Acceleration structure group ID.
        create_gid (int): Creation global ID.
        destroy_gid (Optional[int]): Destruction global ID.
        type (str): AsHandle type.
    """
    as_group_id: str
    create_gid: int
    destroy_gid: Optional[int]
    type: str

@dataclass
class AsRender:
    """
    Represents a render operation for an acceleration structure.

    Attributes:
        as_group_id (str): Acceleration structure group ID.
        as_u_hdl (str): Unique handle.
        frame_index (int): Frame index.
        gid (int): Global ID.
        render_type (str): Render type (e.g., ray_tracing_pipeline).
        access_mode (str): Access mode (read or write).
        submission_id (int): Global submit order of the vkQueueSubmit that produced this row.
        execute_gids (List[int]): Execute GIDs associated with this record (may be empty).
    """
    as_group_id: str
    as_u_hdl: str
    frame_index: int
    gid: int
    render_type: str
    access_mode: str
    submission_id: int
    execute_gids: List[int] = field(default_factory=list)

@dataclass
class BufferCreateInfo:
    """
    Buffer creation information.

    Attributes:
        flags (str): Buffer creation flags.
        sharing_mode (str): Sharing mode.
        size (int): Buffer size in bytes.
        usage (str): Buffer usage flags.
    """
    flags: str
    sharing_mode: str
    size: int
    usage: str

@dataclass
class MemoryRequirements:
    """
    Memory requirements.

    Attributes:
        alignment (int): Memory alignment.
        memory_type_bits (int): Memory type bits.
        size (int): Required memory size.
    """
    alignment: int
    memory_type_bits: int
    size: int

@dataclass
class VulkanBuffer:
    """
    Represents a buffer resource.

    Attributes:
        as_groups (List[str]): List of acceleration structure group IDs.
        bound_memory (str): Bound memory ID.
        create_gid (Optional[int]): Creation global ID.
        create_info (BufferCreateInfo): Buffer creation info.
        destroy_gid (Optional[int]): Destruction global ID.
        memory_requirements (MemoryRequirements): Memory requirements.
        renders (List[str]): List of render IDs.
    """
    as_groups: List[str]
    bound_memory: str
    create_gid: Optional[int]
    create_info: BufferCreateInfo
    destroy_gid: Optional[int]
    memory_requirements: MemoryRequirements
    renders: List[str]

@dataclass
class BufferRender:
    """
    Represents a buffer render operation.

    Attributes:
        buffer_u_hdl (str): Buffer unique handle.
        frame_index (int): Frame index.
        gid (int): Global ID.
        offset (int): Buffer offset.
        render_type (str): Render type.
        size (int): Size in bytes.
        access_mode (str): Access mode (read or write).
        submission_id (int): Global submit order of the vkQueueSubmit that produced this row.
        execute_gids (List[int]): Execute GIDs associated with this record (may be empty).
    """
    buffer_u_hdl: str
    frame_index: int
    gid: int
    offset: int
    render_type: str
    size: int
    access_mode: str
    submission_id: int
    execute_gids: List[int] = field(default_factory=list)

@dataclass
class ImageExtent:
    """
    Image extent dimensions.

    Attributes:
        depth (int): Depth.
        height (int): Height.
        width (int): Width.
    """
    depth: int
    height: int
    width: int

@dataclass
class ImageCreateInfo:
    """
    Image creation information.

    Attributes:
        array_layers (int): Number of array layers.
        extent (ImageExtent): Image extent.
        flags (str): Image creation flags.
        format (str): Image format.
        image_type (str): Image type.
        initial_layout (str): Initial layout.
        mip_levels (int): Number of mip levels.
        samples (str): Sample count.
        tiling (str): Tiling mode.
        usage (str): Image usage flags.
    """
    array_layers: int
    extent: ImageExtent
    flags: str
    format: str
    image_type: str
    initial_layout: str
    mip_levels: int
    samples: str
    tiling: str
    usage: str

@dataclass
class VulkanImage:
    """
    Represents an image resource.

    Attributes:
        bound_memory (str): Bound memory ID.
        create_gid (Optional[int]): Creation global ID.
        create_info (ImageCreateInfo): Image creation info.
        destroy_gid (Optional[int]): Destruction global ID.
        memory_requirements (MemoryRequirements): Memory requirements.
        renders (List[str]): List of render IDs.
    """
    bound_memory: str
    create_gid: Optional[int]
    create_info: ImageCreateInfo
    destroy_gid: Optional[int]
    memory_requirements: MemoryRequirements
    renders: List[str]

@dataclass
class ImageRender:
    """
    Represents an image render operation.

    Attributes:
        array_layer (int): Array layer index.
        frame_index (int): Frame index.
        gid (int): Global ID.
        image_u_hdl (str): Image unique handle.
        mip_level (int): Mip level.
        render_type (str): Render type.
        access_mode (str): Access mode (read or write).
        submission_id (int): Global submit order of the vkQueueSubmit that produced this row.
        execute_gids (List[int]): Execute GIDs associated with this record (may be empty).
    """
    array_layer: int
    frame_index: int
    gid: int
    image_u_hdl: str
    mip_level: int
    render_type: str
    access_mode: str
    submission_id: int
    execute_gids: List[int] = field(default_factory=list)

@dataclass
class TensorCreateInfo:
    """
    Tensor creation information.

    Attributes:
        dimension_count (int): Number of tensor dimensions.
        format (str): Tensor element format.
        size (int): Total tensor size in bytes.
    """
    dimension_count: int
    format: str
    size: int

@dataclass
class VulkanTensorARM:
    """
    Represents a tensor resource (VK_ARM_tensors extension).

    Attributes:
        dimension_count (int): Number of tensor dimensions.
        format (str): Tensor element format.
        renders (List[str]): List of render IDs referencing this tensor.
        size (int): Total tensor size in bytes.
        bound_memory (Optional[str]): Bound memory UID (e.g. "uid_2289").
            Present in Lepus L8+ output; None for older binaries.
        memory_requirements (Optional[MemoryRequirements]): Memory requirements.
            Present in Lepus L8+ output; None for older binaries.
        create_gid (Optional[int]): Creation global ID. Lepus L8+.
        destroy_gid (Optional[int]): Destruction global ID. Lepus L8+.
        alias_resources (List[str]): UIDs of images/buffers that share the same device memory at
            the same offset and size (tensor alias). Present in Lepus L10+ output.
        dimensions (List[int]): Tensor dimension extents. Lepus L11+.
        strides (List[int]): Tensor stride values. Lepus L11+.
        tiling (Optional[str]): Tensor tiling mode (e.g. VK_TENSOR_TILING_OPTIMAL_ARM). Lepus L11+.
        usage (Optional[str]): Tensor usage flags as string. Lepus L11+.
    """
    dimension_count: int
    format: str
    renders: List[str]
    size: int
    bound_memory: Optional[str] = None
    memory_requirements: Optional[MemoryRequirements] = None
    create_gid: Optional[int] = None
    destroy_gid: Optional[int] = None
    alias_resources: List[str] = field(default_factory=list)
    dimensions: List[int] = field(default_factory=list)
    strides: List[int] = field(default_factory=list)
    tiling: Optional[str] = None
    usage: Optional[str] = None

@dataclass
class TensorRender:
    """
    Represents a tensor render operation (access during a dispatch).

    Attributes:
        access_mode (str): Access mode (read or write).
        frame_index (int): Frame index of the dispatch command.
        gid (int): Global ID of the dispatch command.
        render_type (str): Render type (e.g., data_graph_dispatch).
        tensor_uid (str): Unique handle of the accessed tensor.
        submission_id (Optional[int]): Global submit order of the vkQueueSubmit that produced this row.
        execute_gids (List[int]): Execute GIDs associated with this record (may be empty).
    """
    access_mode: str
    frame_index: int
    gid: int
    render_type: str
    tensor_uid: str
    submission_id: Optional[int] = None
    execute_gids: List[int] = field(default_factory=list)

@dataclass
class TensorFootprint:
    """
    Tensor footprint data.

    Attributes:
        tensors (Dict[str, VulkanTensorARM]): Tensors indexed by UID.
        renders (Dict[str, TensorRender]): Render operations indexed by render ID.
    """
    tensors: Dict[str, VulkanTensorARM] = field(default_factory=dict)
    renders: Dict[str, TensorRender] = field(default_factory=dict)


@dataclass
class MemoryBoundResource:
    """
    A resource (buffer, image, or tensor) bound to a VkDeviceMemory handle.

    Attributes:
        uid (str): Resource unique handle UID.
        resource_type (str): Resource type — "buffer", "image", or "tensor".
        offset (int): Byte offset within the memory allocation.
        size (int): Byte size of the bound region.
    """
    uid: str
    resource_type: str
    offset: int
    size: int


@dataclass
class MemoryHandleInfo:
    """
    A VkDeviceMemory allocation with all resources bound to it.

    Attributes:
        uid (str): Memory handle UID (e.g. "uid_2289").
        allocate_size (int): Total allocation size in bytes.
        bound_resources (List[MemoryBoundResource]): Resources bound to this allocation.
    """
    uid: str
    allocate_size: int
    bound_resources: List[MemoryBoundResource] = field(default_factory=list)


@dataclass
class MemoryFootprintData:
    """
    Collection of all VkDeviceMemory handles in the trace.

    Attributes:
        handles (List[MemoryHandleInfo]): Memory handle entries.
    """
    handles: List[MemoryHandleInfo] = field(default_factory=list)


@dataclass
class AccelerationStructureFootprint:
    """
    Acceleration structure footprint data.

    Attributes:
        as_groups (Dict[str, AsGroup]): Acceleration structure groups.
        builds (Dict[str, Build]): Build operations.
        handles (Dict[str, AsHandle]): Handles.
        renders (Dict[str, AsRender]): Render operations.
    """
    as_groups: Dict[str, AsGroup]
    builds: Dict[str, Build]
    handles: Dict[str, AsHandle]
    renders: Dict[str, AsRender]

@dataclass
class BufferFootprint:
    """
    Buffer footprint data.

    Attributes:
        buffers (Dict[str, VulkanBuffer]): Buffers.
        renders (Dict[str, BufferRender]): Render operations.
    """
    buffers: Dict[str, VulkanBuffer]
    renders: Dict[str, BufferRender]

@dataclass
class ImageFootprint:
    """
    Image footprint data.

    Attributes:
        images (Dict[str, VulkanImage]): Images.
        renders (Dict[str, ImageRender]): Render operations.
    """
    images: Dict[str, VulkanImage]
    renders: Dict[str, ImageRender]

@dataclass
class ResourceFootprintData:
    """
    Root data structure for resource footprint analysis results.

    Attributes:
        acceleration_structure_footprint (AccelerationStructureFootprint): Acceleration structure footprint.
        buffer_footprint (BufferFootprint): Buffer footprint.
        image_footprint (ImageFootprint): Image footprint.
        submissions (Dict[str, FootprintSubmissionInfo]): Submission table keyed by global submit order.
        tensor_footprint (TensorFootprint): Tensor footprint (VK_ARM_tensors).
        memory_footprint (MemoryFootprintData): VkDeviceMemory handle footprint.
            Present in Lepus L9+ output; empty for older binaries.
    """
    acceleration_structure_footprint: AccelerationStructureFootprint
    buffer_footprint: BufferFootprint
    image_footprint: ImageFootprint
    submissions: Dict[str, FootprintSubmissionInfo]
    tensor_footprint: TensorFootprint = field(default_factory=TensorFootprint)
    memory_footprint: MemoryFootprintData = field(default_factory=MemoryFootprintData)
