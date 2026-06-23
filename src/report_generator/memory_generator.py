from report_generator.memory_parser import MemoryParser, RANK_KEY_TO_COLUMN, RANK_KEY_TO_HEADER, AS_OMM_COLUMNS, NGP_COLUMNS
from report_generator.blocks import CompositeBlock, EmptyBlock, HeadingBlock, ImageBlock, PageBlock, TableBlock
from file_ops.file_bundle import *
from plugin.memory_profiler import *
import pandas as pd

class MemoryReportGenerator:

    def __init__(self, memory_parser: MemoryParser, file_bundle : FileBundle):
        self.memory_parser = memory_parser
        self.file_bundle = file_bundle

    def generate_memory_profiler_pages(self):
        return [PageBlock(
            title="Memory",
            path="/memory/_index.md",
            content_blocks=[
                self._generate_gid_memory_footprint_block(),
                self._generate_frame_memory_footprint_block(),
                self._generate_rt_memory_footprint_block(),
                self._generate_as_memory_footprint_block(),
                self._generate_omm_memory_footprint_block(),
                self._generate_ngp_memory_footprint_block(),
                self._generate_memory_rank_block("total_mem_peek_rank"),
                self._generate_memory_rank_block("as_mem_peek_rank"),
                self._generate_memory_rank_block("buf_mem_peek_rank"),
                self._generate_memory_rank_block("img_mem_peek_rank"),
                self._generate_memory_rank_block("scrt_buf_mem_peek_rank"),
                self._generate_memory_rank_block("blas_mem_peek_rank"),
                self._generate_memory_rank_block("tlas_mem_peek_rank"),
                self._generate_memory_rank_block("tensor_mem_peek_rank"),
                self._generate_memory_rank_block("data_graph_session_mem_peek_rank")
            ]
        )]

    def _generate_gid_memory_footprint_block(self):
        blocks = HeadingBlock("GID Memory Footprint", level=2)
        for file in [f.absolute_path for f in self.file_bundle.get_files(MemoryProfilerHugoFilePattern.MEMORY_HEAP_GID_GRAPH_LINK.value)]: 
            blocks += HeadingBlock(os.path.basename(file), level=3)
            blocks += ImageBlock(
                src=f"/{os.path.relpath(file, self.file_bundle.get_bundle_entry().join(HugoFilePattern.STATIC_FILES.value.flag))}"
            )
        return blocks

    def _generate_frame_memory_footprint_block(self):
        blocks = HeadingBlock("Frame Memory Footprint", level=2)
        for file in [f.absolute_path for f in self.file_bundle.get_files(MemoryProfilerHugoFilePattern.MEMORY_HEAP_FRAME_GRAPH_LINK.value)]: 
            blocks += HeadingBlock(os.path.basename(file), level=3)
            blocks += ImageBlock(
                src=f"/{os.path.relpath(file, self.file_bundle.get_bundle_entry().join(HugoFilePattern.STATIC_FILES.value.flag))}"
            )
        return blocks

    def _format_as_omm_df(self, sort_by: str) -> pd.DataFrame:
        data = self.memory_parser.total_as_omm_data
        df = pd.DataFrame(data, columns=AS_OMM_COLUMNS)
        df = df.sort_values(by=sort_by, ascending=False).head(10).reset_index(drop=True)
        for col in ["Total AS(mem+scratch) (MB)", "Total OMM(mem+scratch) (MB)", "Total RT(mem+scratch) (MB)"]:
            df[col] = df[col].apply(lambda x: f"{float(x):.4f}")
        df.set_index("Device Id", inplace=True)
        return df

    def _generate_rt_memory_footprint_block(self):
        blocks = HeadingBlock("Total RT Memory Footprint Top 10 (AS+OMM)", level=2)
        df = self._format_as_omm_df("Total RT(mem+scratch) (MB)")
        blocks += TableBlock(dataframe=df)
        return blocks

    def _generate_as_memory_footprint_block(self):
        blocks = HeadingBlock("Total AS Memory Footprint Top 10 (mem+scratch)", level=2)
        df = self._format_as_omm_df("Total AS(mem+scratch) (MB)")
        blocks += TableBlock(dataframe=df)
        return blocks

    def _generate_omm_memory_footprint_block(self):
        blocks = HeadingBlock("Total OMM Memory Footprint Top 10 (mem+scratch)", level=2)
        df = self._format_as_omm_df("Total OMM(mem+scratch) (MB)")
        blocks += TableBlock(dataframe=df)
        return blocks

    def _format_ngp_df(self) -> pd.DataFrame:
        data = self.memory_parser.total_ngp_data
        if not data:
            return pd.DataFrame()
        df = pd.DataFrame(data, columns=NGP_COLUMNS)
        df = df.sort_values(
            by=["Total NGP (MB)", "Gid"],
            ascending=[False, True],
            kind="mergesort"
        ).head(10).reset_index(drop=True)
        for col in ["Tensor (MB)", "Data Graph Session (MB)", "Total NGP (MB)"]:
            df[col] = df[col].apply(lambda x: f"{float(x):.4f}")
        df.set_index("Device Id", inplace=True)
        return df

    def _generate_ngp_memory_footprint_block(self):
        df = self._format_ngp_df()
        if df.empty:
            return EmptyBlock()
        blocks = HeadingBlock("Total NGP Memory Footprint Top 10 (Tensor + Data Graph Session)", level=2)
        blocks += TableBlock(dataframe=df)
        return blocks

    def _generate_memory_rank_block(self, json_key: str):
        all_rows = self.memory_parser.rank_data
        if not all_rows[json_key]:
            return EmptyBlock()
        blocks = HeadingBlock(RANK_KEY_TO_HEADER[json_key], level=2)
        columns = ["Device Id", "Heap Flag", "Frame", "Gid", "Api Name", RANK_KEY_TO_COLUMN[json_key]]
        df = pd.DataFrame(all_rows[json_key], columns=columns)
        df.set_index("Device Id", inplace=True)
        blocks += TableBlock(
            dataframe=df,
            index=True
        )
        return blocks
