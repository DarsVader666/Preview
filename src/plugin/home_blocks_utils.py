from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, List, Sequence, Optional, Dict
from report_generator.hugo_pattern import *

# Public exports
__all__ = [
    "TableColumnSpec",
    "text_col",
    "link_list",
    "link_list_multi",
    "build_table",
]

BlockSpec = Dict[str, Any]
RunInfo = Any  # Avoid import cycles; plugins supply real run_info objects at runtime.
ResultPacket = Any  # Forward type hint (rp objects)


def _hugo_static_relative_url(file_path: str) -> str:
    """Build a URL relative to the Hugo 'static' root.

    Examples:
      - .../lepus_report/static/replay_run_output.log -> replay_run_output.log
      - .../lepus_report/static/task_xxx/static/replay_run_output.log -> task_xxx/static/replay_run_output.log

    Falls back to basename if we can't infer the static root.
    """
    if not file_path:
        return ""

    norm = os.path.normpath(file_path)
    parts = norm.split(os.sep)

    static_flag = HugoFilePattern.STATIC_FILES.value.flag

    try:
        hugo_idx = parts.index(HUGO_DIR_NAME)
        # Prefer the first 'static' that occurs under lepus_report.
        static_idx = parts.index(static_flag, hugo_idx + 1)
        rel_parts = parts[static_idx + 1 :]
        return "/".join(rel_parts)
    except ValueError:
        # Best-effort: use the last 'static' segment if present.
        if static_flag in parts:
            static_idx = len(parts) - 1 - parts[::-1].index(static_flag)
            rel_parts = parts[static_idx + 1 :]
            return "/".join(rel_parts)
        return os.path.basename(norm)


@dataclass
class TableColumnSpec:
    """
    Describes one table column.

    header: Column header text.
    extractor: (rp, run_info) -> BlockSpec
    """
    header: str
    extractor: Callable[[ResultPacket, RunInfo], BlockSpec]


def _link_block(url: str, text: str) -> BlockSpec:
    return {
        "type": "LinkBlock",
        "args": {"url": url, "text": text, "inline": False},
    }

def _composite_block(items: List[BlockSpec], delimiter: str = "\n") -> BlockSpec:
    return {
        "type": "CompositeBlock",
        "args": {
            "blocks": items,
            "delimiter": delimiter
        },
    }

def _list_block(items: List[BlockSpec]) -> BlockSpec:
    return {
        "type": "ListBlock",
        "args": {
            "items": items,
            "ordered": False,
        },
    }


def text_col(fn: Callable[[ResultPacket, RunInfo], Any]) -> Callable[[ResultPacket, RunInfo], BlockSpec]:
    """
    Wraps a callable returning a value into a TextBlock-producing extractor.
    """
    def _extract(rp: ResultPacket, run_info: RunInfo) -> BlockSpec:
        value = fn(rp, run_info)
        return {"type": "TextBlock", "args": {"text": str(value)}}
    return _extract


def link_list(pattern) -> Callable[[ResultPacket, RunInfo], BlockSpec]:
    """
    Builds a ListBlock of links for all files matching a single pattern.
    Returns EmptyBlock if no files.
    pattern: Typically an enum.value that the report_bundle.get_files understands.
    """
    def _extract(rp: ResultPacket, run_info: RunInfo) -> BlockSpec:
        report_bundle = getattr(rp, "report_bundle", None)
        if not report_bundle:
            return {"type": "EmptyBlock"}

        files = report_bundle.get_files(pattern)
        if not files:
            return {"type": "EmptyBlock"}
        items = [
            _link_block(_hugo_static_relative_url(getattr(f, "absolute_path", "")), getattr(f, "base_name", f.get_file_name()))
            for f in files
        ]
        return _composite_block(items, delimiter="")
    return _extract


def link_list_multi(patterns: Sequence) -> Callable[[ResultPacket, RunInfo], BlockSpec]:
    """
    Builds a ListBlock aggregating files from multiple patterns.
    Returns EmptyBlock if no files across all patterns.
    """
    def _extract(rp: ResultPacket, run_info: RunInfo) -> BlockSpec:
        report_bundle = getattr(rp, "report_bundle", None)
        if not report_bundle:
            return {"type": "EmptyBlock"}

        agg = []
        for p in patterns:
            agg.extend(report_bundle.get_files(p))
        if not agg:
            return {"type": "EmptyBlock"}
        items = [
            _link_block(_hugo_static_relative_url(getattr(f, "absolute_path", "")), getattr(f, "base_name", f.get_file_name()))
            for f in agg
        ]
        return _composite_block(items, delimiter="")
    return _extract


def build_table(
    headers: List[str],
    columns: List[TableColumnSpec],
    row_filter: Optional[Callable[[ResultPacket, RunInfo], bool]] = None,
) -> BlockSpec:
    """
    Creates a TableBlock spec.

    The evaluator passes named context variables (e.g. rps, plugin, profile).
    We must list 'plugin' explicitly in the rows callable signature; relying
    only on **kwargs causes the evaluator to skip providing it.
    """
    def _rows(rps: List[ResultPacket], plugin, profile=None):
        plugin_name = plugin.get_plugin_name()
        table_rows: List[List[BlockSpec]] = []
        for rp in rps:
            run_info = rp.get_plugin_instance(plugin_name)
            if run_info is None:
                raise RuntimeError(f"RunInfo for plugin '{plugin_name}' not found in ResultPacket.")
            if row_filter and not row_filter(rp, run_info):
                continue
            row_cells = [col.extractor(rp, run_info) for col in columns]
            table_rows.append(row_cells)
        return table_rows

    return {
        "type": "TableBlock",
        "args": {
            "headers": headers,
            "rows": _rows,
            "vertical": False,
        },
    }


# Local imports placed at bottom to minimize risk of circular dependencies.
import os  # noqa: E402