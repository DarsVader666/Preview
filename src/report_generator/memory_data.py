from dataclasses import dataclass, field
from typing import List, Dict, Union

@dataclass
class PeekRankItem:
    gid: int = 0
    api_name: str = ""
    total_alloc_mem_size: int = 0
    total_bound_img_mem_size: int = 0
    total_bound_buf_mem_size: int = 0
    total_bound_as_mem_size: int = 0
    total_bound_tlas_size: int = 0
    total_bound_blas_size: int = 0
    total_bound_scrt_buf_size: int = 0
    total_bound_omm_mem_size: int = 0
    total_bound_omm_scrt_buf_size: int = 0
    total_bound_tensor_mem_size: int = 0
    total_bound_data_graph_session_mem_size: int = 0
    frame: Union[int, str] = "-"  # just frame footprint has

    @staticmethod
    def from_dict(d):
        return PeekRankItem(
            gid=d.get("gid", 0),
            api_name=d.get("api_name", ""),
            total_alloc_mem_size=d.get("total_alloc_mem_size", 0),
            total_bound_img_mem_size=d.get("total_bound_img_mem_size", 0),
            total_bound_buf_mem_size=d.get("total_bound_buf_mem_size", 0),
            total_bound_as_mem_size=d.get("total_bound_as_mem_size", 0),
            total_bound_tlas_size=d.get("total_bound_tlas_size", 0),
            total_bound_blas_size=d.get("total_bound_blas_size", 0),
            total_bound_scrt_buf_size=d.get("total_bound_scrt_buf_size", 0),
            total_bound_omm_mem_size=d.get("total_bound_omm_mem_size", 0),
            total_bound_omm_scrt_buf_size=d.get("total_bound_omm_scrt_buf_size", 0),
            total_bound_tensor_mem_size=d.get("total_bound_tensor_mem_size", 0),
            total_bound_data_graph_session_mem_size=d.get("total_bound_data_graph_session_mem_size", 0),
            frame=d.get("frame", "-")
        )

@dataclass
class HeapMemoryFootprints:
    as_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    blas_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    buf_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    frame_footprints: List[PeekRankItem] = field(default_factory=list)
    gid_footprints: List[PeekRankItem] = field(default_factory=list)
    img_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    omm_buf_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    scrt_buf_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    tlas_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)
    total_mem_peek_rank: List[PeekRankItem] = field(default_factory=list)

    @staticmethod
    def from_dict(d):
        def parse_list(key):
            return [PeekRankItem.from_dict(x) for x in d.get(key, [])]
        return HeapMemoryFootprints(
            as_mem_peek_rank=parse_list("as_mem_peek_rank"),
            blas_mem_peek_rank=parse_list("blas_mem_peek_rank"),
            buf_mem_peek_rank=parse_list("buf_mem_peek_rank"),
            frame_footprints=parse_list("frame_footprints"),
            gid_footprints=parse_list("gid_footprints"),
            img_mem_peek_rank=parse_list("img_mem_peek_rank"),
            omm_buf_mem_peek_rank=parse_list("omm_buf_mem_peek_rank"),
            scrt_buf_mem_peek_rank=parse_list("scrt_buf_mem_peek_rank"),
            tlas_mem_peek_rank=parse_list("tlas_mem_peek_rank"),
            total_mem_peek_rank=parse_list("total_mem_peek_rank"),
        )

@dataclass
class Device:
    gid_to_frameid: Dict[str, str]
    heap_memory_footprints: Dict[str, HeapMemoryFootprints]
    heapid_to_properties: Dict[str, str]

    @staticmethod
    def from_dict(d):
        heap_memory_footprints = {
            k: HeapMemoryFootprints.from_dict(v)
            for k, v in d.get("heap_memory_footprints", {}).items()
        }
        return Device(
            gid_to_frameid=d.get("gid_to_frameid", {}),
            heap_memory_footprints=heap_memory_footprints,
            heapid_to_properties=d.get("heapid_to_properties", {})
        )

@dataclass
class MemoryData:
    devices: Dict[str, Device]
    instance: str

    @staticmethod
    def from_dict(d):
        devices = {k: Device.from_dict(v) for k, v in d.get("devices", {}).items()}
        return MemoryData(
            devices=devices,
            instance=d.get("instance", "")
        )
