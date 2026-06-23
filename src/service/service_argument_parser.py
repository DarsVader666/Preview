import os
import json
import shlex
from typing import Tuple, Dict, List
from util.constants import *
from util.argument_parser import *
from file_ops.content_manager import *
from jsonpath_ng import jsonpath, parse
from setuptools.dist import strtobool
from plugin import *

class ServiceArgumentParser(LepusArgumentParser):
    def __init__(self, service_home_path : str, description : str):
        super().__init__(service_home_path, description)

    def _parse_extra_args(self, parser : argparse.ArgumentParser):
        parser.add_argument('--platform', required=True, choices=[platform.value for platform in Platform], help='Platform of the test device.')
        parser.add_argument('--plugin-args', required=True, help='Plugin args for plugin configs.')
        parser.add_argument("--static", action="store_true")
        parser.add_argument("--merged", action="store_true",
                            help='Run both static_analyzer (x64) and layer tasks and merge results into one report, currently only supported for CoreAnalyzer plugin.')
        parser.add_argument("--serve", action="store_true", help='Whether to start a http server to serve the report.')
        trace_exclusive_group = parser.add_mutually_exclusive_group(required=True)
        trace_exclusive_group.add_argument('--content-url', help='Content URL')
        trace_exclusive_group.add_argument('--vulkan-app', help='Vulkan app path')
        parser.add_argument('--app-args', required=False, default="", type=str, help='Vulkan app args')
        parser.add_argument('--app-envs', required=False, help='Vulkan app envs')
        parser.add_argument('--hostnames', default=[], type=str, nargs='+', required=False, help='The host names of arm device')
        parser.add_argument('--ai', action="store_true")
        parser.add_argument('--skip-archive', action='store_true', help='Skip archive logic if this flag is set.')
        parser.add_argument('--skip-battery-check', action='store_true', help='Skip Android battery-level gate.')

    def _finalize_args(self, org_args):
        content_type = None
        if org_args.content_url:
            org_args.content_url = org_args.content_url.rstrip(',')
            content_manger = ContentManager.instance(ContentManager)
            content_type = content_manger.parse_content_type(org_args.content_url)
            if not content_type:
                exit(1)
        plugin_args_dict = self._parse_plugins_args(org_args.plugin_args, content_type) if org_args.plugin_args else {}
        for plugin_name, plugin_args in list(plugin_args_dict.items()):
            if plugin_args.get('config_json'):
                plugin = PluginManager.instance(PluginManager).get_plugin(plugin_name)
                plugin_args_dict = plugin.apply_config_json(plugin_args_dict, plugin_name, plugin_args['config_json'])
        plugin_args_dict = self._valid_plugin_args(plugin_args_dict)
        self._args["plugin_args"] = plugin_args_dict
        # Env Parse
        envs_dict = {}
        if org_args.app_envs:
            app_envs = org_args.app_envs.split(' ')
            if len(app_envs) % 2 != 0:
                logger.error(f'[ERROR] The incorrect format of app environment variables.')
            for env_key, env_value in zip(app_envs[0::2], app_envs[1::2]):
                envs_dict[env_key] = env_value
        self._args["app_envs"] = envs_dict
        if org_args.platform in [Platform.ARM64.value, Platform.ARM32.value] and org_args.hostnames is None:
            logger.error(f"[ERROR] Host name is required if platform is {org_args.platform}.")
            exit(1)
    
    def _valid_plugin_args(self, plugin_args_dict) -> Dict:
        target_plugins = list(plugin_args_dict.keys())
        for name in target_plugins:
            plugin = PluginManager.instance(PluginManager).get_plugin(name)
            if plugin.is_run_independently() and len(target_plugins) != 1:
                logger.error(f"[ERROR] Plugin {name} is currently only allowed to exist independently.")
                exit(1)
            if isinstance(plugin, ParameterizedPlugin):
                if not plugin.valid_arguments(plugin_args_dict[name]):
                    exit(1)
        if self._args["static"] and self._args["merged"]:
            logger.error("[ERROR] --static and --merged are mutually exclusive.")
            exit(1)
        if self._args["merged"] and self._args.get("vulkan_app"):
            logger.error("[ERROR] --merged does not support --vulkan-app; use --content-url.")
            exit(1)
        if self._args["static"]:
            for plugin_name in plugin_args_dict.keys():
                if not PluginManager.instance(PluginManager).get_plugin(plugin_name).is_static_support():
                    logger.error("[ERROR] The chosen plugin does not support static testing.")
                    exit(1)
            if self._args["platform"] not in [Platform.X64.value, Platform.X86.value]:
                logger.error("[ERROR] Static test only support on linux platform.")
                exit(1)
        if self._args["merged"]:
            non_ca = [name for name in plugin_args_dict.keys() if name != CoreAnalyzer.__name__]
            if non_ca:
                logger.error(f"[ERROR] --merged is only supported for CoreAnalyzer. Unsupported plugin(s): {non_ca}")
                exit(1)
        return plugin_args_dict

    def _parse_plugins_args(self, org_plugin_args : str, content_type : str):
        plugin_commands = PluginManager.instance(PluginManager).get_plugin_names()
        plugin_commands.append("TraceSlice")
        org_plugin_args_dict = defaultdict(list)
        current_command = ""
        for arg in shlex.split(org_plugin_args, posix=False):
            if arg in plugin_commands:
                current_command = arg
                org_plugin_args_dict[current_command] = []
                continue
            if current_command:
                org_plugin_args_dict[current_command].append(arg)
                continue
            logger.error(f"[ERROR] Wrong format of plugin args '{org_plugin_args}'.")
            logger.error(f"[ERROR] The support plugin command '{' '.join(plugin_commands)}'.")
            exit(1)
        plugin_args_dict = {}
        for plugin_name, plugin_arg_list in org_plugin_args_dict.items():
            if plugin_name == "TraceSlice":
                plugin_name = plugin_name + content_type.capitalize()
            plugin_args_dict[plugin_name] = self._parse_plugin_args(plugin_name, plugin_arg_list)
        for plugin_name in plugin_args_dict.keys():
            plugin_args_dict[plugin_name]["static"] = self._args["static"]
        return plugin_args_dict
    
    def _parse_jq_expr_args(self, org_jq_exprs : List[str], plugin : Plugin):
        jq_exprs = {}
        if len(org_jq_exprs) % 2 != 0:
            logger.error(f'[ERROR] The jq expressions for config must be provided in key-value pairs.')
            exit(1)
        for jq_expr, value in zip(org_jq_exprs[0::2], org_jq_exprs[1::2]):
            matches = parse(jq_expr).find(plugin._config_json.content)
            if matches:
                value_type = type(matches[0].value)
                if value_type.__name__ == "int" or value_type.__name__ == "str":
                    jq_exprs[jq_expr] = value_type(value)
                elif value_type.__name__ == "bool":
                    jq_exprs[jq_expr] = value_type(strtobool(value))
                elif value_type.__name__ == "list" or value_type.__name__ == "dict":
                    jq_exprs[jq_expr] = json.loads(value)
            else:
                logger.error(f'[ERROR] Invalid jq expressions format provided. Jq expression {jq_expr}.')
                exit(1)
        return jq_exprs
    
    def _parse_plugin_args(self, plugin_name : str, plugin_arg_list : List):
        plugin_parser = argparse.ArgumentParser(prog=plugin_name, allow_abbrev=False)
        plugin_manager = PluginManager.instance(PluginManager)
        plugin = plugin_manager.get_plugin(plugin_name)
        if plugin_name in plugin_manager.get_parameterized_plugin_names():
            plugin.add_arguments(plugin_parser)
        plugin_parser.add_argument("--config-jq-expr", default=[], required=False, nargs="+")
        plugin_parser.add_argument("--config-json", default='', required=False, type=str)
        plugin_vars = vars(plugin_parser.parse_args(plugin_arg_list))
        jq_expr_vars = self._parse_jq_expr_args(plugin_vars["config_jq_expr"], plugin)
        plugin_vars["config_jq_expr"] = jq_expr_vars
        return plugin_vars
