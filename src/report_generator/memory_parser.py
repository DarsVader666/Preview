
# Common constants for memory parsing and reporting
RANK_KEY_TO_COLUMN = {
    "total_mem_peek_rank": "Total Allocate Memory Size (MB)",
    "as_mem_peek_rank": "Total Bound AS Memory Size (MB)",
    "buf_mem_peek_rank": "Total Bound Buffer Memory Size (MB)",
    "img_mem_peek_rank": "Total Bound Image Memory Size (MB)",
    "scrt_buf_mem_peek_rank": "Total Bound Scratch Buffer Memory Size (MB)",
    "blas_mem_peek_rank": "Total Bound BLAS Memory Size (MB)",
    "tlas_mem_peek_rank": "Total Bound TLAS Memory Size (MB)",
    "tensor_mem_peek_rank": "Total Bound Tensor Memory Size (MB)",
    "data_graph_session_mem_peek_rank": "Total Bound Data Graph Session Memory Size (MB)",
}
RANK_KEY_TO_HEADER = {
    "total_mem_peek_rank": "Total Memory Footprint Rank",
    "as_mem_peek_rank": "AS Memory Footprint Rank",
    "buf_mem_peek_rank": "Buffer Memory Footprint Rank",
    "img_mem_peek_rank": "Image Memory Footprint Rank",
    "scrt_buf_mem_peek_rank": "Scratch Buffer Memory Footprint Rank",
    "blas_mem_peek_rank": "BLAS Memory Footprint Rank",
    "tlas_mem_peek_rank": "TLAS Memory Footprint Rank",
    "tensor_mem_peek_rank": "Tensor Memory Footprint Rank",
    "data_graph_session_mem_peek_rank": "Data Graph Session Memory Footprint Rank"
}
AS_OMM_COLUMNS = [
    "Device Id", "Heap Flag", "Frame", "Gid", "Gid->Frame", "Api Name",
    "Total AS(mem+scratch) (MB)", "Total OMM(mem+scratch) (MB)", "Total RT(mem+scratch) (MB)"
]
NGP_COLUMNS = [
    "Device Id", "Heap Flag", "Frame", "Gid", "Gid->Frame", "Api Name",
    "Tensor (MB)", "Data Graph Session (MB)", "Total NGP (MB)"
]

import json
import math
from report_generator.memory_data import MemoryData
from file_ops.file import *


class MemoryParser:
    KEY_TO_COLUMN = RANK_KEY_TO_COLUMN
    KEY_TO_ATTRIBUTE = {
        "total_mem_peek_rank": "total_alloc_mem_size",
        "as_mem_peek_rank": "total_bound_as_mem_size",
        "buf_mem_peek_rank": "total_bound_buf_mem_size",
        "img_mem_peek_rank": "total_bound_img_mem_size",
        "scrt_buf_mem_peek_rank": "total_bound_scrt_buf_mem_size",
        "blas_mem_peek_rank": "total_bound_blas_size",
        "tlas_mem_peek_rank": "total_bound_tlas_size",
        "tensor_mem_peek_rank": "total_bound_tensor_mem_size",
        "data_graph_session_mem_peek_rank": "total_bound_data_graph_session_mem_size",
    }
    COMPUTED_RANK_KEYS = {"tensor_mem_peek_rank", "data_graph_session_mem_peek_rank"}

    def __init__(self, json_file : JsonFile):
        self.data = MemoryData.from_dict(json_file.content)
        self.total_as_omm_data = self._get_total_as_omm_data()
        self.total_ngp_data = self._get_total_ngp_data()
        self.rank_data = self._get_all_rank_data()

    @staticmethod
    def bytes_to_mb(value: int) -> float:
        return value / math.pow(1024, 2)

    def _build_rank_row(self, device_id, heap_id, mem, key):
        col_name = self.KEY_TO_COLUMN[key]
        attr = self.KEY_TO_ATTRIBUTE[key]
        return {
            "Device Id": device_id,
            "Heap Flag": heap_id,
            "Frame": mem.frame,
            "Gid": mem.gid,
            "Api Name": mem.api_name,
            col_name: f'{self.bytes_to_mb(getattr(mem, attr, 0)):.4f}'
        }

    @staticmethod
    def _rank_distinct_footprints(footprints, attrs, limit=10):
        entries = []
        seen_values = set()
        def total(mem):
            return sum(getattr(mem, attr, 0) for attr in attrs)
        for mem in footprints:
            values = tuple(getattr(mem, attr, 0) for attr in attrs)
            if sum(values) == 0 or values in seen_values:
                continue
            seen_values.add(values)
            entries.append(mem)
        return sorted(entries, key=lambda mem: (-total(mem), mem.gid))[:limit]

    def _get_all_rank_data(self):
        all_rows = {key: [] for key in self.KEY_TO_COLUMN}
        for device_id, device_memory in self.data.devices.items():
            for heap_id, heap_memory in device_memory.heap_memory_footprints.items():
                for key in self.KEY_TO_COLUMN:
                    entries = getattr(heap_memory, key, [])
                    if key in self.COMPUTED_RANK_KEYS:
                        attr = self.KEY_TO_ATTRIBUTE[key]
                        entries = self._rank_distinct_footprints(heap_memory.gid_footprints, (attr,))
                    for mem in entries:
                        all_rows[key].append(self._build_rank_row(device_id, heap_id, mem, key))
        return all_rows

    @staticmethod
    def _find_frame_by_gid(gid, gid_to_frameid):
        gid_keys = sorted(int(k) for k in gid_to_frameid.keys())
        gid_int = int(gid)
        for k in gid_keys:
            if gid_int <= k:
                return int(gid_to_frameid[str(k)])
        return int(gid_to_frameid[str(gid_keys[-1])]) if gid_keys else 1

    def _build_as_omm_row(self, device_id, heap_id, footprint, gid_to_frameid):
        total_as = footprint.total_bound_as_mem_size + footprint.total_bound_scrt_buf_size
        total_omm = footprint.total_bound_omm_mem_size + footprint.total_bound_omm_scrt_buf_size
        total_rt = total_as + total_omm
        gid = footprint.gid
        gid_to_frame = self._find_frame_by_gid(gid, gid_to_frameid)
        return {
            "Device Id": device_id,
            "Heap Flag": heap_id,
            "Frame": footprint.frame,
            "Gid": gid,
            "Gid->Frame": gid_to_frame,
            "Api Name": footprint.api_name,
            "Total AS(mem+scratch) (MB)": round(self.bytes_to_mb(total_as), 4),
            "Total OMM(mem+scratch) (MB)": round(self.bytes_to_mb(total_omm), 4),
            "Total RT(mem+scratch) (MB)": round(self.bytes_to_mb(total_rt), 4)
        }

    def _get_total_as_omm_data(self):
        rows = []
        for device_id, device in self.data.devices.items():
            gid_to_frameid = device.gid_to_frameid
            for heap_id, heap in device.heap_memory_footprints.items():
                for footprint in heap.gid_footprints:
                    rows.append(self._build_as_omm_row(device_id, heap_id, footprint, gid_to_frameid))
        return rows

    def _build_ngp_row(self, device_id, heap_id, footprint, gid_to_frameid):
        tensor = footprint.total_bound_tensor_mem_size
        session = footprint.total_bound_data_graph_session_mem_size
        total_ngp = tensor + session
        gid = footprint.gid
        gid_to_frame = self._find_frame_by_gid(gid, gid_to_frameid)
        return {
            "Device Id": device_id,
            "Heap Flag": heap_id,
            "Frame": footprint.frame,
            "Gid": gid,
            "Gid->Frame": gid_to_frame,
            "Api Name": footprint.api_name,
            "Tensor (MB)": round(self.bytes_to_mb(tensor), 4),
            "Data Graph Session (MB)": round(self.bytes_to_mb(session), 4),
            "Total NGP (MB)": round(self.bytes_to_mb(total_ngp), 4)
        }

    def _get_total_ngp_data(self):
        rows = []
        for device_id, device in self.data.devices.items():
            gid_to_frameid = device.gid_to_frameid
            for heap_id, heap in device.heap_memory_footprints.items():
                for footprint in self._rank_distinct_footprints(
                    heap.gid_footprints,
                    ("total_bound_tensor_mem_size", "total_bound_data_graph_session_mem_size")
                ):
                    rows.append(self._build_ngp_row(device_id, heap_id, footprint, gid_to_frameid))
        return rows
