from typing import List, Dict
from file_ops.file import *

class ContentSelector:
    def __init__(self, config_resouces : Dict[str, JsonFile]):
        self._content_list_json = config_resouces["standard_list_config"].content
        self._custom_content_list_json = config_resouces["custom_list_config"].content
        self._content_gids_json = config_resouces["gid_config"].content
        self._content_information_json = config_resouces["information_config"].content
        
    def filter_content(self) -> List[str]:
        pass

class WeeklyContentSelector(ContentSelector):
    def __init__(
            self,
            config_resouces : Dict[str, JsonFile],
            run_rt_contents: bool = True,
            run_common_contents: bool = True):
        super().__init__(config_resouces)
        if not run_rt_contents and not run_common_contents:
            run_rt_contents = True
            run_common_contents = True
        self._run_rt_contents = run_rt_contents
        self._run_common_contents = run_common_contents

    def _is_rt_content(self, content_name: str) -> bool:
        tags = self._content_information_json.get(content_name, {}).get("tags", [])
        return "RT_tracking" in tags or "ray_query" in tags
    
    def filter_content(self):
        conten_name_list = []
        for content in self._content_list_json["content_selection"]:
            if content["name"] in [
                "Traverse_final/1080x2322/foliage_inline_rq_devicebuild",  # vkreplay deadloop in vkGetFenceStatus
                "Traverse_final/1080x2322/scifi1858_inline_rq_devicebuild", # vkreplay deadloop in vkGetFenceStatus
            ]:
                continue
            if (content.get("api_version", "").startswith("vulkan") and content["priority"] >= 97 and "trace_file" in content) \
                or content["name"] in [  # some gfxr content name provided by Zehao
                    "BasemarkBATS_1.2/1920x1080/ivi_gfxr_10fps",
                    "BasemarkBATS_1.2/1920x720/entry_cluster_gfxr",
                    "BasemarkBATS_1.2/1920x720/highend_cluster_gfxr",
                    "BasemarkBATS_1.2/1920x720/lowend_cluster_gfxr",
                    "GFXBench50_5.0.5/1920x1080/aztec_ruins_normal_gfxreconstruct",
                    "GFXBench50_5.0.5/2560x1440/aztec_ruins_high_2k_gfxreconstruct",
                    "GFXBench50_5.0.5/3840x2160/aztec_ruins_high_4k_off_screenmode0_gfxreconstruct"
                ]:
                is_rt = self._is_rt_content(content["name"])
                if is_rt and not self._run_rt_contents:
                    continue
                if not is_rt and not self._run_common_contents:
                    continue
                conten_name_list.append(content["name"])
        conten_name_list.extend([content["name"] for content in self._custom_content_list_json])
        return conten_name_list
    
class PrecommitContentSelector(ContentSelector):
    def __init__(self, config_resouces : Dict[str, JsonFile]):
        super().__init__(config_resouces)
    
    def filter_content(self):
        return [
                "GFXBench50_pc2/1920x1080/aztec_normal_100ms",
                # "Fortnite_28.10.0/1400x632/mountain_town_vktrace",
                "GFXBench50_pc2/2560x1440/aztec_high_100ms",
                "mtkMihoyo2026ProjectA_29082024/1544x720/multidrawoff",
                "3DMark_1.2.70/2560x1440/slingshot_gt1_timelinefixedfps10_compatible_vulkan64",
                "ABENCH_20220126/1280x720/no_stencil_culling_fullscreen_128"
                ]

class ServiceContentSelector(ContentSelector):
    def __init__(self, config_resouces : Dict[str, JsonFile], content_name : str):
        super().__init__(config_resouces)
        self.__content_name = content_name

    def filter_content(self):
        return [self.__content_name]
