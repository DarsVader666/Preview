"""
Resource footprint parser for Hugo page generation.

Provides ResourceFootprintParser and related functions for parsing and querying resource footprint analysis results.
"""
from report_generator.footprint_data import *
from file_ops.file import *

def _parse_tensor_footprint(json_data: dict) -> 'TensorFootprint':
    """Parse the tensor_footprint section of resource_footprint.json."""
    tf_data = json_data.get('tensor_footprint', {})
    tensors = {}
    for k, v in tf_data.get('tensors', {}).items():
        mem_req = None
        if v.get('memory_requirements'):
            mem_req = MemoryRequirements(**v['memory_requirements'])
        create_info = v['create_info']
        tensors[k] = VulkanTensorARM(
            dimension_count=create_info['dimension_count'],
            format=create_info['format'],
            renders=v.get('renders', []),
            size=mem_req.size if mem_req else 0,
            bound_memory=v.get('bound_memory'),
            memory_requirements=mem_req,
            create_gid=v.get('create_gid'),
            destroy_gid=v.get('destroy_gid'),
            alias_resources=v.get('alias_resources', []),
            dimensions=v.get('dimensions', []),
            strides=v.get('strides', []),
            tiling=create_info.get('tiling'),
            usage=create_info.get('usage'),
        )
    renders = {}
    for k, v in tf_data.get('renders', {}).items():
        render_data = dict(v)
        if 'tensor_u_hdl' in render_data:
            render_data['tensor_uid'] = render_data.pop('tensor_u_hdl')
        renders[k] = TensorRender(**render_data)
    return TensorFootprint(tensors=tensors, renders=renders)


def _parse_memory_footprint(json_data: dict) -> 'MemoryFootprintData':
    """Parse the memory_footprint section of resource_footprint.json (Lepus L9+)."""
    mf_data = json_data.get('memory_footprint', {})
    handles = []
    for uid, entry in mf_data.items():
        bound = [
            MemoryBoundResource(
                uid=r['uid'],
                resource_type=r['type'],
                offset=r['offset'],
                size=r['size'],
            )
            for r in entry.get('bound_resources', [])
        ]
        handles.append(MemoryHandleInfo(
            uid=uid,
            allocate_size=entry['allocate_size'],
            bound_resources=bound,
        ))
    return MemoryFootprintData(handles=handles)

def parse_resource_footprint_json(json_data: dict) -> ResourceFootprintData:
    """
    Parses resource footprint JSON data into ResourceFootprintData.

    Args:
        json_data (dict): JSON data to parse.

    Returns:
        ResourceFootprintData: Parsed resource footprint data.
    
    Raises:
        ValueError: If required fields are missing or data is malformed.
    """
    try:
        # Backward compatible with footprint JSON produced before the submission-order rework:
        # older output has no top-level 'submissions' table, so default to empty rather than KeyError.
        submissions_data = json_data.get('submissions', {})
        submissions = {str(k): FootprintSubmissionInfo(**v) for k, v in submissions_data.items()}

        # Parse acceleration structure footprint
        as_fp_data = json_data.get('as_footprint', {})
        as_groups = {k: AsGroup(**v) for k, v in as_fp_data.get('as_groups', {}).items()}
        builds = {k: Build(**v) for k, v in as_fp_data.get('builds', {}).items()}
        handles = {k: AsHandle(**v) for k, v in as_fp_data.get('handles', {}).items()}
        as_renders = {k: AsRender(**v) for k, v in as_fp_data.get('renders', {}).items()}
        
        as_footprint = AccelerationStructureFootprint(
            as_groups=as_groups,
            builds=builds,
            handles=handles,
            renders=as_renders
        )
        
        # Parse buffer footprint
        buf_fp_data = json_data.get('buffer_footprint', {})
        buffers = {}
        for k, v in buf_fp_data.get('buffers', {}).items():
            if 'create_info' not in v or 'memory_requirements' not in v:
                raise KeyError(f"Buffer {k} missing 'create_info' or 'memory_requirements'")
            create_info = BufferCreateInfo(**v['create_info'])
            mem_req = MemoryRequirements(**v['memory_requirements'])
            buffers[k] = VulkanBuffer(
                as_groups=v.get('as_groups', []),
                bound_memory=v['bound_memory'],
                create_gid=v.get('create_gid'),
                create_info=create_info,
                destroy_gid=v.get('destroy_gid'),
                memory_requirements=mem_req,
                renders=v.get('renders', [])
            )
        buffer_renders = {k: BufferRender(**v) for k, v in buf_fp_data.get('renders', {}).items()}
        
        buffer_footprint = BufferFootprint(
            buffers=buffers,
            renders=buffer_renders
        )
        
        # Parse image footprint
        img_fp_data = json_data.get('image_footprint', {})
        images = {}
        for k, v in img_fp_data.get('images', {}).items():
            if 'create_info' not in v or 'memory_requirements' not in v:
                raise KeyError(f"Image {k} missing 'create_info' or 'memory_requirements'")
            if 'extent' not in v['create_info']:
                raise KeyError(f"Image {k} create_info missing 'extent'")
            extent = ImageExtent(**v['create_info']['extent'])
            create_info = ImageCreateInfo(
                array_layers=v['create_info']['array_layers'],
                extent=extent,
                flags=v['create_info']['flags'],
                format=v['create_info']['format'],
                image_type=v['create_info']['image_type'],
                initial_layout=v['create_info']['initial_layout'],
                mip_levels=v['create_info']['mip_levels'],
                samples=v['create_info']['samples'],
                tiling=v['create_info']['tiling'],
                usage=v['create_info']['usage']
            )
            mem_req = MemoryRequirements(**v['memory_requirements'])
            images[k] = VulkanImage(
                bound_memory=v['bound_memory'],
                create_gid=v.get('create_gid'),
                create_info=create_info,
                destroy_gid=v.get('destroy_gid'),
                memory_requirements=mem_req,
                renders=v.get('renders', [])
            )
        image_renders = {k: ImageRender(**v) for k, v in img_fp_data.get('renders', {}).items()}
        
        image_footprint = ImageFootprint(
            images=images,
            renders=image_renders
        )
        
        return ResourceFootprintData(
            acceleration_structure_footprint=as_footprint,
            buffer_footprint=buffer_footprint,
            image_footprint=image_footprint,
            submissions=submissions,
            tensor_footprint=_parse_tensor_footprint(json_data),
            memory_footprint=_parse_memory_footprint(json_data),
        )
    except KeyError as e:
        raise ValueError(f"Missing required field in resource footprint JSON: {e}")
    except TypeError as e:
        raise ValueError(f"Invalid data type in resource footprint JSON: {e}")
    except Exception as e:
        raise ValueError(f"Failed to parse resource footprint JSON: {e}")

class ResourceFootprintParser:
    def __init__(self, json_file : JsonFile, anchor_func=None):
        """
        Initializes ResourceFootprintParser.

        Args:
            json_file (JsonFile): JSON file containing resource footprint data.
            anchor_func (callable, optional): Function to generate anchor links, 
                                             takes (base_path, id) and returns anchor URL.
                                             If provided, enables automatic link generation.

        Returns:
            None
        """
        self.data = parse_resource_footprint_json(json_file.content)
        self._link_maps_cache = None
        self._anchor_func = anchor_func

    # Availability checks (for generators)
    def has_as_group_data(self) -> bool:
        return bool(getattr(self.data.acceleration_structure_footprint, 'as_groups', None))

    def has_as_build_data(self) -> bool:
        return bool(getattr(self.data.acceleration_structure_footprint, 'builds', None))

    def has_as_handle_data(self) -> bool:
        return bool(getattr(self.data.acceleration_structure_footprint, 'handles', None))

    def has_as_render_data(self) -> bool:
        return bool(getattr(self.data.acceleration_structure_footprint, 'renders', None))

    def has_buffer_handle_data(self) -> bool:
        return bool(getattr(self.data.buffer_footprint, 'buffers', None))

    def has_image_handle_data(self) -> bool:
        return bool(getattr(self.data.image_footprint, 'images', None))

    def has_tensor_handle_data(self) -> bool:
        return bool(getattr(self.data.tensor_footprint, 'tensors', None))

    def has_memory_handle_data(self) -> bool:
        return bool(getattr(self.data.memory_footprint, 'handles', None))

    # Acceleration Structure methods
    def get_as_group(self, as_group_id: str) -> AsGroup:
        """
        Gets an acceleration structure group by ID.

        Args:
            as_group_id (str): Acceleration structure group ID.

        Returns:
            AsGroup: Acceleration structure group object.
        """
        return self.data.acceleration_structure_footprint.as_groups.get(as_group_id)

    def get_build(self, build_id: str) -> Build:
        """
        Gets a build operation by ID.

        Args:
            build_id (str): Build ID.

        Returns:
            Build: Build object.
        """
        return self.data.acceleration_structure_footprint.builds.get(build_id)

    def get_handle(self, handle_id: str) -> AsHandle:
        """
        Gets a handle by ID.

        Args:
            handle_id (str): Handle ID.

        Returns:
            AsHandle: Handle object.
        """
        return self.data.acceleration_structure_footprint.handles.get(handle_id)

    def get_as_render(self, render_id: str) -> AsRender:
        """
        Gets an acceleration structure render operation by ID.

        Args:
            render_id (str): Render ID.

        Returns:
            AsRender: Acceleration structure render object.
        """
        return self.data.acceleration_structure_footprint.renders.get(render_id)

    # Buffer methods
    def get_buffer(self, buffer_id: str) -> VulkanBuffer:
        """
        Gets a buffer by ID.

        Args:
            buffer_id (str): Buffer ID.

        Returns:
            Buffer: Buffer object.
        """
        return self.data.buffer_footprint.buffers.get(buffer_id)

    def get_buffer_render(self, render_id: str) -> BufferRender:
        """
        Gets a buffer render operation by ID.

        Args:
            render_id (str): Render ID.

        Returns:
            BufferRender: Buffer render object.
        """
        return self.data.buffer_footprint.renders.get(render_id)

    # Image methods
    def get_image(self, image_id: str) -> Image:
        """
        Gets an image by ID.

        Args:
            image_id (str): Image ID.

        Returns:
            Image: Image object.
        """
        return self.data.image_footprint.images.get(image_id)

    def get_image_render(self, render_id: str) -> ImageRender:
        """
        Gets an image render operation by ID.

        Args:
            render_id (str): Render ID.

        Returns:
            ImageRender: Image render object.
        """
        return self.data.image_footprint.renders.get(render_id)

    # Tensor methods
    def get_tensor(self, tensor_id: str) -> 'VulkanTensorARM':
        """
        Gets a tensor by ID.

        Args:
            tensor_id (str): Tensor unique handle ID.

        Returns:
            VulkanTensorARM: Tensor object.
        """
        return self.data.tensor_footprint.tensors.get(tensor_id)

    def get_tensor_render(self, render_id: str) -> 'TensorRender':
        """
        Gets a tensor render operation by ID.

        Args:
            render_id (str): Render ID.

        Returns:
            TensorRender: Tensor render object.
        """
        return self.data.tensor_footprint.renders.get(render_id)


    def list_as_groups(self):
        """
        Lists all acceleration structure group IDs.

        Returns:
            List[str]: List of acceleration structure group IDs.
        """
        return list(self.data.acceleration_structure_footprint.as_groups.keys())

    def list_builds(self):
        """
        Lists all build IDs.

        Returns:
            List[str]: List of build IDs.
        """
        return list(self.data.acceleration_structure_footprint.builds.keys())

    def list_handles(self):
        """
        Lists all handle IDs.

        Returns:
            List[str]: List of handle IDs.
        """
        return list(self.data.acceleration_structure_footprint.handles.keys())

    def list_as_renders(self):
        """
        Lists all acceleration structure render IDs.

        Returns:
            List[str]: List of acceleration structure render IDs.
        """
        return list(self.data.acceleration_structure_footprint.renders.keys())

    # List methods for buffers
    def list_buffers(self):
        """
        Lists all buffer IDs.

        Returns:
            List[str]: List of buffer IDs.
        """
        return list(self.data.buffer_footprint.buffers.keys())

    def list_buffer_renders(self):
        """
        Lists all buffer render IDs.

        Returns:
            List[str]: List of buffer render IDs.
        """
        return list(self.data.buffer_footprint.renders.keys())

    # List methods for images
    def list_images(self):
        """
        Lists all image IDs.

        Returns:
            List[str]: List of image IDs.
        """
        return list(self.data.image_footprint.images.keys())

    def list_image_renders(self):
        """
        Lists all image render IDs.

        Returns:
            List[str]: List of image render IDs.
        """
        return list(self.data.image_footprint.renders.keys())

    # List methods for tensors
    def list_tensors(self):
        """
        Lists all tensor IDs.

        Returns:
            List[str]: List of tensor unique handle IDs.
        """
        return list(self.data.tensor_footprint.tensors.keys())

    def list_tensor_renders(self):
        """
        Lists all tensor render IDs.

        Returns:
            List[str]: List of tensor render IDs.
        """
        return list(self.data.tensor_footprint.renders.keys())

    @staticmethod
    def format_pass_id(pass_id: int) -> str:
        """
        Format pass ID as Pass00.
        
        Args:
            pass_id (int): Pass ID to format.
        
        Returns:
            str: Formatted pass ID string.
        """
        return f"Pass_{pass_id}"

    @staticmethod
    def format_render_type(render_type: str) -> str:
        """
        Convert render type from snake_case to TitleCase.
        
        Args:
            render_type (str): Render type in snake_case.
        
        Returns:
            str: Render type in TitleCase.
        """
        return render_type.replace("_", " ").title().replace(" ", "")
    @staticmethod
    def normalize_resource_id(resource_id: str):
            """Normalize resource IDs possibly decorated with debug marker names.

            StageMergeDebugMarkerObjectNames may decorate UIDs like:
                "uid_1430" -> "uid_1430 (Some_Name)"

            For stable cross-page anchors and link lookups, we treat the base UID
            before the first " (" as the canonical id.
            """
            if not isinstance(resource_id, str):
                    return resource_id
            # Keep the UID prefix; drop optional " (name)" suffix.
            return resource_id.split(" (", 1)[0]

    @staticmethod
    def format_render_link_text(idx: int, render_type: str, submission_id: int, frame_index: int, gid: int, pass_id: int, access_mode: str, param1: int, param2: int, param_labels: tuple = ("Offset", "Size")) -> str:
        """
        Generate render link text in format: 'FP0: RenderType_GID_123_Frame_45_Pass_00_Read_Offset_0_Size_100'.
        
        Args:
            idx (int): Footprint index.
            render_type (str): Render type string.
            frame_index (int): Frame index.
            pass_id (int): Pass ID.
            access_mode (str): Access mode (read/write).
            param1 (int): First parameter value (offset or mip_level).
            param2 (int): Second parameter value (size or array_layer).
            param_labels (tuple): Labels for param1 and param2. Defaults to ("Offset", "Size").
        
        Returns:
            str: Formatted link text.
        """
        render_type_formatted = ResourceFootprintParser.format_render_type(render_type)
        pass_str = ResourceFootprintParser.format_pass_id(pass_id) if pass_id else ""
        access_str = access_mode.capitalize()
        render_area_str = f"{param_labels[0]}_{param1}_{param_labels[1]}_{param2}"
        pass_fragment = f"_{pass_str}" if pass_str else ""
        return f"FP{idx}: Submit_{submission_id}_{render_type_formatted}_GID_{gid}_Frame_{frame_index}{pass_fragment}_{access_str}_{render_area_str}"

    def build_link_maps(self, anchor_func):
        """
        Build all link maps for cross-referencing footprint pages.
        
        Args:
            anchor_func: Function to generate anchor links, takes (base_path, id) and returns anchor URL.
        
        Returns:
            dict: Dictionary containing all link mappings with keys:
                - 'as_handle': AS handle link map
                - 'as_group': AS group link map
                - 'as_build': AS build link map
                - 'as_render': AS render link map
                - 'buffer': Buffer handle link map
                - 'buffer_render': Buffer render link map (with sequential indices)
                - 'image': Image handle link map
                - 'image_render': Image render link map (with sequential indices)
                - 'tensor': Tensor handle link map
        """
        link_maps = {
            'as_handle': {},
            'as_group': {},
            'as_build': {},
            'as_render': {},
            'buffer': {},
            'buffer_render': {},
            'image': {},
            'image_render': {},
            'tensor': {},
        }
        
        # Build AS link maps
        for handle_id in self.data.acceleration_structure_footprint.handles:
            anchor_id = ResourceFootprintParser.normalize_resource_id(handle_id)
            url = anchor_func('/footprint/as_handle', anchor_id)
            link_maps['as_handle'][handle_id] = url
            if anchor_id != handle_id and anchor_id not in link_maps['as_handle']:
                link_maps['as_handle'][anchor_id] = url
        
        for group_id in self.data.acceleration_structure_footprint.as_groups:
            anchor_id = ResourceFootprintParser.normalize_resource_id(group_id)
            url = anchor_func('/footprint/as_group', anchor_id)
            link_maps['as_group'][group_id] = url
            if anchor_id != group_id and anchor_id not in link_maps['as_group']:
                link_maps['as_group'][anchor_id] = url
        
        for build_id in self.data.acceleration_structure_footprint.builds:
            anchor_id = ResourceFootprintParser.normalize_resource_id(build_id)
            url = anchor_func('/footprint/as_build', anchor_id)
            link_maps['as_build'][build_id] = url
            if anchor_id != build_id and anchor_id not in link_maps['as_build']:
                link_maps['as_build'][anchor_id] = url
        
        for render_id in self.data.acceleration_structure_footprint.renders:
            anchor_id = ResourceFootprintParser.normalize_resource_id(render_id)
            url = anchor_func('/footprint/as_render', anchor_id)
            link_maps['as_render'][render_id] = url
            if anchor_id != render_id and anchor_id not in link_maps['as_render']:
                link_maps['as_render'][anchor_id] = url
        
        # Build buffer link maps
        for buffer_id in self.data.buffer_footprint.buffers:
            anchor_id = ResourceFootprintParser.normalize_resource_id(buffer_id)
            url = anchor_func('/footprint/buffer_handle', anchor_id)
            link_maps['buffer'][buffer_id] = url
            if anchor_id != buffer_id and anchor_id not in link_maps['buffer']:
                link_maps['buffer'][anchor_id] = url
        
        # Build buffer render link map with sequential indices
        for idx, render_id in enumerate(self.data.buffer_footprint.renders):
            link_maps['buffer_render'][render_id] = anchor_func('/footprint/buffer_render', f"footprint-{idx}")
        
        # Build image link maps
        for image_id in self.data.image_footprint.images:
            anchor_id = ResourceFootprintParser.normalize_resource_id(image_id)
            url = anchor_func('/footprint/image_handle', anchor_id)
            link_maps['image'][image_id] = url
            if anchor_id != image_id and anchor_id not in link_maps['image']:
                link_maps['image'][anchor_id] = url
        
        # Build image render link map with sequential indices
        for idx, render_id in enumerate(self.data.image_footprint.renders):
            link_maps['image_render'][render_id] = anchor_func('/footprint/image_render', f"footprint-{idx}")

        # Build tensor link maps
        for tensor_id in self.data.tensor_footprint.tensors:
            anchor_id = ResourceFootprintParser.normalize_resource_id(tensor_id)
            url = anchor_func('/footprint/tensor_handle', anchor_id)
            link_maps['tensor'][tensor_id] = url
            if anchor_id != tensor_id and anchor_id not in link_maps['tensor']:
                link_maps['tensor'][anchor_id] = url
        
        return link_maps

    @property
    def link_maps(self):
        """
        Get link maps with lazy loading and caching.
        Note: This property requires anchor_func to be set first.
        Prefer using build_link_maps() directly in most cases.
        """
        return self._link_maps_cache

    def set_link_maps_cache(self, link_maps: dict):
        """
        Set the cached link maps.
        
        Args:
            link_maps (dict): Link maps dictionary to cache.
        """
        self._link_maps_cache = link_maps

    def clear_link_maps_cache(self):
        """Clear the cached link maps."""
        self._link_maps_cache = None

    def get_link_maps(self, anchor_func):
        """
        Get or build link maps with caching.
        
        Args:
            anchor_func: Function to generate anchor links, takes (base_path, id) and returns anchor URL.
            
        Returns:
            dict: Link maps dictionary with all resource type mappings.
        """
        self._anchor_func = anchor_func  # Store for lazy initialization
        if self._link_maps_cache is None:
            self._link_maps_cache = self.build_link_maps(anchor_func)
        return self._link_maps_cache

    def get_link(self, resource_id: str, resource_type: str = None) -> str:
        """
        Get link for a resource by ID. If resource_type is not provided, searches all types.
        Auto-initializes link maps if anchor_func was previously set via get_link_maps().
        
        Args:
            resource_id (str): Resource unique ID
            resource_type (str, optional): Type of resource to search in. If None, searches all types.
        
        Returns:
            str: Link URL or None if not found
        """
        # Auto-initialize if anchor_func was set but cache is empty
        if not self._link_maps_cache and self._anchor_func:
            self._link_maps_cache = self.build_link_maps(self._anchor_func)
        
        if not self._link_maps_cache:
            return None
            
        normalized_id = ResourceFootprintParser.normalize_resource_id(resource_id)

        if resource_type:
            # Search in specific resource type
            type_map = self._link_maps_cache.get(resource_type, {})
            return type_map.get(resource_id) or type_map.get(normalized_id)

        # Search across all resource types (since IDs are unique)
        for type_map in self._link_maps_cache.values():
            if resource_id in type_map:
                return type_map[resource_id]
            if normalized_id in type_map:
                return type_map[normalized_id]
        return None

    def get_as_handle_link(self, handle_id: str) -> str:
        """
        Get link for AS handle.
        
        Args:
            handle_id (str): AS handle ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(handle_id, 'as_handle')

    def get_as_group_link(self, group_id: str) -> str:
        """
        Get link for AS group.
        
        Args:
            group_id (str): AS group ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(group_id, 'as_group')

    def get_as_build_link(self, build_id: str) -> str:
        """
        Get link for AS build.
        
        Args:
            build_id (str): Build ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(build_id, 'as_build')

    def get_as_render_link(self, render_id: str) -> str:
        """
        Get link for AS render.
        
        Args:
            render_id (str): Render ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(render_id, 'as_render')

    def get_buffer_link(self, buffer_id: str) -> str:
        """
        Get link for buffer.
        
        Args:
            buffer_id (str): Buffer ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(buffer_id, 'buffer')
    
    def get_as_link(self, as_id: str) -> str:
        """
        Get link for acceleration structure (handle).
        
        Args:
            as_id (str): Acceleration structure ID
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(as_id, 'as_handle')

    def get_buffer_render_link(self, render_id: str) -> str:
        """
        Get link for buffer render.
        
        Args:
            render_id (str): Buffer render ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(render_id, 'buffer_render')

    def get_image_link(self, image_id: str) -> str:
        """
        Get link for image.
        
        Args:
            image_id (str): Image ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(image_id, 'image')

    def get_image_render_link(self, render_id: str) -> str:
        """
        Get link for image render.
        
        Args:
            render_id (str): Image render ID
            
        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(render_id, 'image_render')

    def get_tensor_link(self, tensor_id: str) -> str:
        """
        Get link for tensor handle.

        Args:
            tensor_id (str): Tensor unique handle ID

        Returns:
            str: Link URL or None if not found
        """
        return self.get_link(tensor_id, 'tensor')
