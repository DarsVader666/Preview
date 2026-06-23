# overview_provider.py
import time
import os
from typing import List, Dict, Any

from plugin.core_analyzer import CoreAnalyzerHugoFilePattern
from plugin.memory_profiler import MemoryProfilerHugoFilePattern

class OverviewProvider:
    """
    A provider that composes the 'Overview' section:
      - Heading 'Overview'
      - Info list: Content URL, Update Time
      - A single CardsBlock that contains per-plugin CardBlocks
    Only used when profile == 'service'.
    """

    def get_home_blocks(self, profile: str = "service") -> List[Dict[str, Any]]:
        if profile != "service":
            return []

        # Content URL from the first ResultPacket (if any)
        content_url_text = lambda rps: (
            f"Content URL: {rps[0].content.content_name}" if rps else "Content URL: (N/A)"
        )

        # Device information from task.device using polymorphic interface
        # Not shown in static or merged mode (no physical device involved)
        is_static = lambda rps: rps and getattr(rps[0].task, "execution_mode", None) in ("static_analyzer", "merged")

        device_name_text = lambda rps: (
            f"Device Name: {rps[0].task.device.get_device_name()}" 
            if rps and rps[0].task and rps[0].task.device else "Device Name: (N/A)"
        )

        device_gpu_text = lambda rps: (
            f"GPU: {rps[0].task.device.get_gpu_model()}" 
            if rps and rps[0].task and rps[0].task.device else "GPU: (N/A)"
        )

        device_ddk_text = lambda rps: (
            f"DDK: {rps[0].task.device.get_ddk_version()}" 
            if rps and rps[0].task and rps[0].task.device else "DDK: (N/A)"
        )

        # Human-readable update time (server localtime)
        update_time_text = lambda: f"Update Time: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}"

        # Build CoreAnalyzer card link by scanning all rps for a RP graph
        core_analyzer_link = lambda rps: (
            CoreAnalyzerHugoFilePattern.RENDERPASS_CONTENT.value.flag + "/"
            if any(
                getattr(rp, "report_bundle", None)
                and rp.report_bundle.get_files(CoreAnalyzerHugoFilePattern.RP_GRAPH_LINK.value)
                for rp in rps
            )
            else None
        )

        # Build MemoryProfiler card link by scanning all rps for its report link
        memory_profiler_link = lambda rps: (
            MemoryProfilerHugoFilePattern.MEMORY_RESULTS_DIR.value.flag + "/"
            if any(
                getattr(rp, "report_bundle", None)
                and rp.report_bundle.get_files(MemoryProfilerHugoFilePattern.MEMORY_FOOTPRINT_LINK.value)
                for rp in rps
            )
            else None
        )

        # Compose the Overview blocks
        return [
            {"type": "HeadingBlock", "args": {"text": "Overview", "level": 2}},
            {
                "type": "ListBlock",
                "args": {
                    "items": [
                        {"type": "TextBlock", "args": {"text": lambda rps: content_url_text(rps)}},
                        lambda rps: None if is_static(rps) else {"type": "TextBlock", "args": {"text": device_name_text(rps)}},
                        lambda rps: None if is_static(rps) else {"type": "TextBlock", "args": {"text": device_gpu_text(rps)}},
                        lambda rps: None if is_static(rps) else {"type": "TextBlock", "args": {"text": device_ddk_text(rps)}},
                        {"type": "TextBlock", "args": {"text": update_time_text()}},
                    ],
                    "ordered": False,
                },
            },
            {
                "type": "CardsBlock",
                "args": {
                    "cols": 2,
                    "cards": [
                        # Each card is now a callable; returning None hides the card.
                        lambda rps: (
                            {"type": "CardBlock", "args": {"title": "CoreAnalyzer Details", "link": link}}
                            if (link := core_analyzer_link(rps))
                            else None
                        ),
                        lambda rps: (
                            {"type": "CardBlock", "args": {"title": "MemoryProfiler Details", "link": link}}
                            if (link := memory_profiler_link(rps))
                            else None
                        ),
                    ],
                },
            },
        ]