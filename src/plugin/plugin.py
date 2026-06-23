from typing import Any, Callable, List, Dict, Protocol
from argparse import ArgumentParser
from file_ops.file import *
from file_ops.file_bundle import *
from plugin.run_info import *
from pipeline.pipeline_description import *

"""
    Brief:
        Represents a plugin with its configuration, manifest, and execution behavior.

    Attributes:
        _plugin_name (str): The name of the plugin.
        _manifest_json (JsonFile): The manifest file containing metadata about the plugin.
        _config_json (JsonFile): The configuration file specifying plugin settings.
        _library_name (str): The name of the associated library.
        _execution_mode (List[str]): A list of supported execution modes ('layer', 'static_analyzer').
        _independently (bool): Indicates whether the plugin can run independently.
"""
class Plugin:
    def __init__(self, plugin_name : str, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str], independently=False):
        self._plugin_name = plugin_name
        self._manifest_json = manifest_json
        self._config_json = config_json
        self._library_name = library_name
        self._execution_mode = execution_mode
        self._independently = independently

    """Returns the name of the plugin."""
    def get_plugin_name(self):
        return self._plugin_name
    
    """Returns the name of the associated library."""
    def get_library_name(self):
        return self._library_name
    
    """Checks if the plugin supports static analysis."""
    def is_static_support(self):
        return "static_analyzer" in self._execution_mode
    
    """Checks if the plugin is configured to run independently."""
    def is_run_independently(self):
        return self._independently
    
    """Placeholder for retrieving plugin information into the provided dictionary."""
    def create_run_info(self, args_dict : Dict) -> RunInfo:
        return RunInfo()

    def create_dependency_run_info(self, plugin_args : Dict):
        return {}
    
    def create_pipeline_patch(self, run_info : RunInfo, patch_options : PatchOptions) -> PipelinePatch:
        return PipelinePatch()
    
    def create_patch_options(self, test_type : TestType, platform : Platform, execution_mode : str, is_retrace : bool) -> PatchOptions:
        return PatchOptions(test_type, platform, execution_mode, is_retrace)

    def append_output_suffix(self, presentation_name : str, run_info : RunInfo) -> str:
        return presentation_name

    def get_replay_output_patterns(self, run_info : RunInfo) -> Dict[FilePattern, FilePriority]:
        return {}
    
    def get_home_blocks(self, profile: str = "service") -> List[Dict[str, Any]]:
        return None
    
"""
    Brief:
        Represents a plugin that supports parameterized execution via command-line arguments.
"""
class ParameterizedPlugin(Plugin):
    def __init__(self, manifest_json : JsonFile, config_json : JsonFile, library_name : str, execution_mode : List[str], independently : bool = False):
        super().__init__(self.__class__.__name__, manifest_json, config_json, library_name, execution_mode, independently)


    """Adds plugin-specific command-line arguments to the given parser."""
    def add_arguments(self, parser : ArgumentParser):
        pass

    """Returns if the arguments are valid, False otherwise."""
    def valid_arguments(self, args_dict : Dict) -> bool:
        return True

    """Applies a --config-json string to plugin_args_dict. Override in subclasses that support --config-json."""
    def apply_config_json(self, plugin_args_dict : Dict, plugin_name : str, config_json_str : str) -> Dict:
        return plugin_args_dict

class HomeBlocksProvider(Protocol):
    BlockSpec = Dict[str, Any]
    """Any plugin that can provide blocks for the Home page implements this."""
    def get_home_blocks(self, profile: str = "service") -> List[BlockSpec]:
        """
        Returns a list of BlockSpec (possibly nested) for the given profile.
        Values inside args can be literals, nested BlockSpec, lists of BlockSpec, or callables.
        The parser will evaluate callables using a named context (rps, rp, plugin, profile).
        """
        ...