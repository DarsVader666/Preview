
from dataclasses import dataclass
import inspect
import time
from typing import DefaultDict, List, Dict, Any, Optional
from plugin.overview_provider import OverviewProvider
from plugin.plugin import Plugin
from util.device import ResultPacket

@dataclass
class EvalContext:
    """Context whose fields can be injected into callables by parameter name."""
    plugin: Any
    rps: List[Any]
    profile: str
    rp: Optional[Any] = None
    idx: Optional[int] = None

class BlockSpecParser:
    """
    Fully-abstract evaluator:
    - Does not know 'table', 'overview', or 'cards'.
    - Recursively resolves callables using the evaluation context.
    - Drops None in lists (so plugins can conditionally return None to hide blocks/cards).
    """

    def _call_with(self, fn, ctx: EvalContext):
        if not callable(fn):
            return fn
        sig = inspect.signature(fn)
        kwargs = {}
        for name in sig.parameters.keys():
            if hasattr(ctx, name):
                val = getattr(ctx, name)
                if val is not None:
                    kwargs[name] = val
        return fn(**kwargs)

    def _eval(self, node: Any, ctx: EvalContext) -> Any:
        # If callable, execute and evaluate the result again.
        if callable(node):
            return self._eval(self._call_with(node, ctx), ctx)

        # Dict: evaluate values.
        if isinstance(node, dict):
            out = {k: self._eval(v, ctx) for k, v in node.items()}
            # Optional meta: remove when visibility is false
            if out.get("visible") is False:
                return None
            out.pop("visible", None)
            return out

        # List: evaluate and drop None
        if isinstance(node, list):
            return [v for v in (self._eval(v, ctx) for v in node) if v is not None]

        # Literals: return as-is
        return node

    def evaluate(self, plugin: Any, rps: List[Any], profile: str) -> List[Dict[str, Any]]:
        raw = plugin.get_home_blocks(profile=profile)
        return self._eval(raw, EvalContext(plugin=plugin, rps=rps, profile=profile))

class HomeDataParser:
    """
    Aggregates plugin outputs:
    - Adds an OverviewProvider first (only for profile == 'service'), then all real plugins.
    - Returns { section_name: [evaluated BlockSpec, ...], ... } preserving order.
    """
    def __init__(self, result_packets: List[Any], profile: str = "service"):
        self.result_packets = result_packets
        self.profile = profile
        self._evaluator = BlockSpecParser()

    def get_plugin_packets(self) -> Dict[Any, List[Any]]:
        plugin_packets: Dict[Any, List[Any]] = {}
        for rp in self.result_packets:
            for plugin in rp.run_info_dict.keys():
                plugin_packets.setdefault(plugin, []).append(rp)
        return plugin_packets

    def get_home_data(self) -> Dict[str, List[Dict[str, Any]]]:
        data: Dict[str, List[Dict[str, Any]]] = {}

        # 1) Overview first when profile == 'service'
        if self.profile == "service":
            overview = OverviewProvider()  # defined below
            blocks = self._evaluator.evaluate(overview, self.result_packets, profile=self.profile)
            if blocks:
                data["Overview"] = blocks

        # 2) Then each plugin section
        for plugin, rps in self.get_plugin_packets().items():
            name = plugin.get_plugin_name()
            blocks = self._evaluator.evaluate(plugin, rps, profile=self.profile)
            if blocks:
                data[name] = blocks

        return data