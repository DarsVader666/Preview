import os
import glob
from util.basic_utils import *
from util.singleton import *
from plugin.plugin import *


"""
    Brief:
        Manages the lifecycle and access of plugin instances within the service.

    Attributes:
        _plugin_instance (Dict[str, Plugin]): A dictionary mapping plugin names to their instances.
"""
class PluginManager(Singleton):
    def __init__(self, lepus_home: str):
        self._plugin_instance = self._init_plugin_instance(lepus_home)

    def _init_plugin_instance(self, lepus_home : str):
        plugin_instance = {}
        manifest_entry = os.path.join(lepus_home, "config")
        manifest_file_paths = glob.glob(os.path.join(manifest_entry, "*manifest*.json"))
        parameterized_plugins = [parameterized_plugin.__name__ for parameterized_plugin in ParameterizedPlugin.__subclasses__()]
        for manifest_path in manifest_file_paths:
            try:
                manifest_json = JsonFile(manifest_path)
            except Exception as e:
                logger.error(f"[ERROR] Failed to parse manifest {manifest_path}: {e}")
            plugin_name = manifest_json["plugin_name"]
            try:
                config_file_path = os.path.join(manifest_entry, manifest_json["config_file"])
                config_json = JsonFile(config_file_path)
            except Exception as e:
                logger.error(f"[ERROR] Failed to parse plugin config file {config_file_path}: {e}")
            library_name = manifest_json["plugin_library_name"]
            execution_mode = manifest_json["execution_mode"]
            if plugin_name in parameterized_plugins:
                for cls in ParameterizedPlugin.__subclasses__():
                    if cls.__name__ == plugin_name:
                        plugin_cls = cls
                        break
                if plugin_cls is None:
                    logger.error(f"[ERROR] Failed to find parameterized plugin class {plugin_name}")
                    exit(1)
                plugin = plugin_cls(manifest_json, config_json, library_name, execution_mode)
            else:
                plugin = Plugin(plugin_name, manifest_json, config_json, library_name, execution_mode)
            plugin_instance[plugin_name] = plugin
        return plugin_instance
    
    """Checks if a plugin with the given name exists."""
    def is_plugin_used(self, plugin_name : str) -> bool:
        return plugin_name in self._plugin_instance.keys()
    
    """Retrieves the plugin instance by name."""
    def get_plugin(self, plugin_name : str) -> Plugin:
        return self._plugin_instance[plugin_name]

    """Returns a list of all registered plugin names."""
    def get_plugin_names(self) -> List[str]:
        return list(self._plugin_instance.keys())
    
    """Returns a list of plugin names that are parameterized."""
    def get_parameterized_plugin_names(self) -> List[str]:
        return [self.get_plugin(name).get_plugin_name() for name in self.get_plugin_names() if isinstance(self.get_plugin(name), ParameterizedPlugin)]