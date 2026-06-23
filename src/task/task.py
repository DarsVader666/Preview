from typing import Dict
from util.app_argument import *
from util.constants import *
from plugin.plugin import *
from file_ops.file import *
from file_ops.content import *
from file_ops.file_manager import *

class Task:
    def __init__(self, 
                 lepus_home : Directory, 
                 env_config : JsonFile, 
                 platform : Platform, 
                 run_info_dict : Dict[Plugin, RunInfo], 
                 plugins : List[Plugin],
                 pipeline_description : PipelineDescription,
                 next_task : "TaskFactory",
                 execution_mode : str = None):
        self.lepus_home = lepus_home
        self.env_config = env_config
        self.platform = platform
        self.run_info_dict = run_info_dict
        self.plugins = plugins
        self.pipeline_description = pipeline_description
        self.next_task = next_task
        self.report_bundle = None
        self.ai = False
        self.execution_mode = execution_mode

    def has_plugin(self, plugin_name : str):
        return plugin_name in [plugin.get_plugin_name() for plugin in self.plugins]

    def get_plugins(self) -> List[Plugin]:
        return self.plugins
    
    def get_run_info_dict(self) -> Dict[Plugin, RunInfo]:
        return self.run_info_dict
    
    def get_run_info(self, plugin_name : str) -> RunInfo:
        if self.has_plugin(plugin_name):
            plugin = PluginManager.instance(PluginManager).get_plugin(plugin_name)
            return self.run_info_dict[plugin]
        return None

    def dispatch_device(self, device):
        self.device = device

    def dispatch_workspace(self, workspace : Directory):
        self.workspace = workspace
        self.file_bundle = FileBundle(self.workspace, [])

    def get_name(self):
        output_entry_path = FileManager.instance(FileManager).get_output_entry_path()
        return f"task_{os.path.relpath(self.workspace.absolute_path, output_entry_path)}"
    
    def get_hashed_task_name(self):
        name = self.get_name()
        return f"{name.split('/',1)[0]}_{(__import__('zlib').adler32(name.encode('utf-8')) & 0xFFFF):04x}"
    
    def print_run_info(self):
        logger.debug("[DEBUG] Run Info:")
        for plugin, run_info in self.run_info_dict.items():
            logger.debug(f"[DEBUG] Plugin: {plugin.get_plugin_name()}, Run Info: {run_info.__str__()}")
    
    def enable_ai(self, ai: bool):
        self.ai = ai

class VulkanAppTask(Task):
    def __init__(self, 
                 lepus_home : Directory, 
                 env_config : JsonFile, 
                 platform : Platform, 
                 run_info_dict : Dict[Plugin, RunInfo], 
                 plugins : List[Plugin],
                 pipeline_description : PipelineDescription,
                 next_task : "TaskFactory",
                 vulkan_app : GenericFile,
                 execution_mode : str = None):
        self.vulkan_app = vulkan_app
        super().__init__(lepus_home, env_config, platform, run_info_dict, plugins, pipeline_description, next_task, execution_mode)

    def get_vulkan_app_name(self):
        return self.vulkan_app.get_file_name_without_suffix() if Platform.is_linux_platform(self.platform.value) else self.vulkan_app.absolute_path

    def get_workspace_dir_name(self):
        return self.get_vulkan_app_name()
    
class TraceReplayTask(VulkanAppTask):
    def __init__(self, 
                 lepus_home : Directory, 
                 env_config : JsonFile, 
                 platform : Platform, 
                 run_info_dict : Dict[Plugin, RunInfo], 
                 plugins : List[Plugin],
                 pipeline_description : PipelineDescription,
                 next_task : "TaskFactory",
                 content : Content,
                 execution_mode : str = None):
        self.content = content
        vulkan_app = None
        if Platform.is_android_platform(platform.value):
            vulkan_app = GenericFile(env_config[ConfigKey.VKREPLAY_APK.value]) if self.content.type.value == FileType.VKTRACE.value else GenericFile(env_config[ConfigKey.GFXR_APK.value])
        elif Platform.is_linux_platform(platform.value):
            vulkan_app = GenericFile(env_config[ConfigKey.VKREPLAY_LINUX_BIN.value]) if self.content.type.value == FileType.VKTRACE.value else GenericFile(env_config[ConfigKey.GFXR_LINUX_BIN.value])
        super().__init__(lepus_home, env_config, platform, run_info_dict, plugins, pipeline_description, next_task, vulkan_app, execution_mode)

    def get_workspace_dir_name(self):
        return self.content.content_name
