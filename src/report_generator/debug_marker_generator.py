from collections import defaultdict
import os
import re

from file_ops.graph_generator import FlagInfo
from plugin.core_analyzer import CoreAnalyzerFilePattern, CoreAnalyzerHugoFilePattern
from report_generator.blocks import DbgMarkerBlock, PageBlock
from report_generator.debug_marker_parser import DebugMarkerParser
from report_generator.renderpass_parser import RpResultDataParser, get_trigger_func_link

class DebugMarkerReportGenerator:
    def __init__(self, debug_marker_parser: DebugMarkerParser, rp_result_data_parser: RpResultDataParser):
        self.debug_marker_parser = debug_marker_parser
        self.rp_result_data_parser = rp_result_data_parser
    
    def generate_debug_marker_page(self) -> PageBlock:
        """
        Generates a PageBlock containing debug marker tree view.

        Returns:
            PageBlock: A page block with debug marker details.
        """
        if not self.debug_marker_parser or not self.debug_marker_parser.has_debug_marker_data():
            return None

        debug_marker_file = self.debug_marker_parser.file_bundle.get_files(CoreAnalyzerFilePattern.DEBUG_MARKER.value)
        return PageBlock(
            title="Debug Marker",
            path="/marker/_index.md",
            content_blocks=[
                DbgMarkerBlock(
                    src=os.path.basename(debug_marker_file[0].absolute_path),
                    body=self._generate_marker_tree_body()
                )
            ]
        )
    
    def _generate_marker_tree_body(self):
        """
        Generates the body content for the debug marker tree view.

        Returns:
            str: The body content as a string.
        """
        # Collect flat commands from renderpass parser frames (new schema: no pass begin/end ranges)
        commands = []
        frame_list = [int(i) for i in self.debug_marker_parser.get_frame_index_list()]
        for frame_idx in frame_list:
            for node in self.rp_result_data_parser.get_nodes(frame_idx):
                pass_id_str = self.rp_result_data_parser.get_node_padding_index(frame_idx, node.index)
                rp_object_name = self.debug_marker_parser.get_marker_object_name_by_uid(node.renderpass)
                pass_name = f"Pass {pass_id_str}" + (f" ({rp_object_name})" if rp_object_name else "")
                path_base = f"{CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.fill(['/', f'frame_{frame_idx}/pass_{pass_id_str}'])}/"
                if "graphics_pipeline" in node.flags:
                    same_draw_api_count = defaultdict(int)
                    for trigger_func_info in getattr(node.extra_info.graphics_pass, 'trigger_func_infos', []):
                        commands.append({
                            "gid": trigger_func_info.gid,
                            "name": trigger_func_info.func_name,
                            "link": get_trigger_func_link(path_base, trigger_func_info.func_name, same_draw_api_count[trigger_func_info.func_name]),
                            "pass": {"name": pass_name, "link": path_base}
                        })
                        same_draw_api_count[trigger_func_info.func_name] += 1
                elif "compute_pipeline" in node.flags:
                    tf = node.extra_info.compute_pass.trigger_func_info
                    commands.append({
                        "gid": tf.gid,
                        "name": tf.func_name,
                        "link": get_trigger_func_link(path_base, tf.func_name),
                        "pass": {"name": pass_name, "link": path_base}
                    })
                elif "ray_tracing_pipeline" in node.flags:
                    tf = node.extra_info.rtp_pass.trigger_func_info
                    commands.append({
                        "gid": tf.gid,
                        "name": tf.func_name,
                        "link": get_trigger_func_link(path_base, tf.func_name),
                        "pass": {"name": pass_name, "link": path_base}
                    })
                else:
                    begin_gid, _ = self.rp_result_data_parser.get_node_gids(frame_idx, node.index)
                    flags = [flag.strip() for flag in node.flags.split("|")]
                    cmd_name = "|".join([FlagInfo.get_flag_info(flag)[0] for flag in flags])
                    commands.append({
                        "gid": begin_gid,
                        "name": cmd_name + " Command",
                        # No distinct command link
                        "pass": {"name": pass_name, "link": path_base}
                    })

        lines = ["commands:"]
        for cmd in commands:
            lines.append(f"  - name: {cmd['name']}")
            if cmd.get('gid') is not None:
                lines.append(f"    gid: {cmd['gid']}")
            if cmd.get('link'):
                lines.append(f"    link: {cmd['link']}")
            p = cmd.get('pass', {})
            lines.append("    pass:")
            if p.get('name'):
                lines.append(f"      name: {p['name']}")
            if p.get('link'):
                lines.append(f"      link: {p['link']}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"