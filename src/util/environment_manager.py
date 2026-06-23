from util.constants import *
from util.device import *
from task.task import *

class EnvironmentManagerLinux(Singleton):
    def __init__(self):
        pass

    def insert_env_variable(self, device : Device, key : str, value : str):
        if isinstance(device, ARM64Device):
            device.insert_env(key, value)
        elif isinstance(device, X64Device):
            os.environ[key] = f'{os.environ.get(key)}:{value}' if os.environ.get(key) else f'{value}'
    
    def delete_env_variable(self, device : Device, key : str, value : str):
        # TODO
        if isinstance(device, ARM64Device):
            device.clean_env(key, value)
        elif isinstance(device, X64Device):
            variables = os.environ.get(key, '')
            variables_arr = variables.split(':')
            if value in variables_arr:
                variables_arr.remove(value)
            os.environ[key] = ':'.join(variables_arr) if variables_arr else ''

    def clean_env_variable(self, device : Device, key : str):
        if isinstance(device, ARM64Device):
            device.clean_env(key)
        elif isinstance(device, X64Device) or device is None:
            os.environ.pop(key, None)
    
class EnvironmentManagerAndroid(Singleton):
    def __init__(self):
        pass

    def insert_prop(self, device : Device, key : str, value : str):
        device.adb_shell(['setprop', key, value])
    
    def delete_prop(self, device : Device, key : str):
        device.adb_shell(['setprop', key, '""'])

    def get_prop(self, device : Device, key : str):
        return device.adb_shell(['getprop', key])

    def insert_settings(self, device : Device, key : str, value : str):
        device.adb_shell(['settings', 'put', 'global', key, value])
    
    def delete_settings(self, device : Device, key : str):
        device.adb_shell(['settings', 'delete', 'global', key])

class LayerEnvironmentManager(EnvironmentManagerAndroid, EnvironmentManagerLinux):
    def __init__(self):
        self._layer_count = 0
    
    def enable_trace_layer(self, device : Device, platform : Platform, layer_name : str):
        self._layer_count += 1
        if platform.value in [Platform.ARM32.value, Platform.ARM64.value, Platform.X64.value, Platform.X64.value]:
            self.insert_env_variable(device, 'VK_INSTANCE_LAYERS', layer_name)
        elif platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            self.insert_prop(device, f"debug.vulkan.layer.{self._layer_count}", layer_name)
        else:
            pass
    
    # Need Test
    def disable_trace_layer(self, device : Device, platform : Platform, layer_name : str):
        if platform.value in [Platform.ARM32.value, Platform.ARM64.value, Platform.X64.value, Platform.X64.value]:
            self.delete_env_variable(device, 'VK_INSTANCE_LAYERS', layer_name)
        elif platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            target_layer_index = -1
            for i in range(1, self._layer_count + 1):
                if self.get_prop(device, f"debug.vulkan.layer.{i}") == target_layer_index:
                    target_layer_index = i
                self.delete_prop(device, f"debug.vulkan.layer.{target_layer_index}")
        else:
            pass
        self._layer_count -= 1
    
    def disable_all_layer(self, device : Device, platform : Platform):
        if platform.value in [Platform.ARM32.value, Platform.ARM64.value, Platform.X64.value, Platform.X64.value]:
            self.clean_env_variable(device, 'VK_INSTANCE_LAYERS')
        elif platform.value in [Platform.ANDROID.value, Platform.ANDROID32.value]:
            for i in range(1, 10):
                self.delete_prop(device, f"debug.vulkan.layer.{i}")
        else:
            pass
        self._layer_count = 0