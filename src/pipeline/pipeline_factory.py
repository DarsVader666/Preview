import inspect
import copy
import ast
from file_ops.file import *
from task.task import *
from .pipeline_stages import *
from .pipeline import *
from .pipeline_mainline import *

class PipelineFactory:
    def __init__(self, task : Task, description : PipelineDescription):
        self._task = task
        self._config = JsonFile(description.pipeline_config_path)
        self._variable_pool = description.variable_pool
        self._pipeline_patch = description.pipeline_patch

    def fill_variable_pool(self, remote_workspace : Directory):
        content = self._task.content if isinstance(self._task, TraceReplayTask) else None
        vulkan_app_path = self._task.vulkan_app.absolute_path if isinstance(self._task, VulkanAppTask) else None
        self._variable_pool.generate_variable(self._task.workspace, remote_workspace, self._task.lepus_home, self._task.platform, content, vulkan_app_path)
    
    def create(self) -> Pipeline:
        name = self._config["name"]
        pipeline = Pipeline(self._task, StageVaring(self._task), name=name)
        def variable_resolve_func(val):
            if isinstance(val, str):
                return re.sub(r'\${(.*?)}', lambda m: str(self._variable_pool.variable_pool.get(m.group(1), m.group(0))), val)
            return val
        logger.debug("[DEBUG] Create pipeline with below pipeline patch:")
        self._pipeline_patch.print()
        for stage_config in self._config["stages"]:
            try:
                mainline_id = MainlineId[stage_config["mainline_id"]]  
            except KeyError:
                logger.error(f"[ERROR] Mainline id {stage_config['mainline_id']} is not a valid member of the enum.")
                exit(-1)
            stage_kwargs = {}
            stage_kwargs["task"] = self._task
            stage_kwargs["variable_resolve_func"] = variable_resolve_func
            # Prepend
            prepend_items = self._pipeline_patch.get_patch_items(mainline_id, StageOperationType.PREPEND)
            for item in prepend_items:
                cls_name = item.stage_cls
                attribute = stage_kwargs.copy()
                attribute.update(self.parse_field(item.stage_attribute, self._variable_pool.variable_pool, cls_name))
                stage = self._create_pipeline_stage(cls_name, attribute)
                if stage != None:
                    pipeline.add_stage(stage)
                else:
                    logger.error(f"[ERROR] Pipeline Stage load with error while initializing the stage {cls_name}.")
                    exit(-1)
            # Replace
            replace_items = self._pipeline_patch.get_patch_items(mainline_id, StageOperationType.REPLACE)
            if len(replace_items) > 0:
                item = max(replace_items, key=lambda x: x.priority)
                cls_name = item.stage_cls
                attribute = stage_kwargs.copy()
                attribute.update(self.parse_field(item.stage_attribute, self._variable_pool.variable_pool, cls_name))
                stage = self._create_pipeline_stage(cls_name, attribute)
                if stage != None:
                    pipeline.add_stage(stage)
                else:
                    logger.error(f"[ERROR] Pipeline Stage load with error while initializing the stage {cls_name}.")
                    exit(-1)
            else:
                # Remove
                remove_items = self._pipeline_patch.get_patch_items(mainline_id, StageOperationType.REMOVE)
                if len(remove_items) <= 0:
                    cls_name = stage_config["name"]
                    attribute = stage_kwargs.copy()
                    if "attribute" in stage_config:
                        attribute.update(self.parse_field(stage_config["attribute"], self._variable_pool.variable_pool, cls_name))
                    stage = self._create_pipeline_stage(cls_name, attribute)
                    if stage != None:
                        stage._alias = f"{stage._alias} (Mainline)" if stage._alias else f"{stage.__class__.__name__} (Mainline)"
                        pipeline.add_stage(stage)
                    else:
                        logger.error(f"[ERROR] Pipeline Stage load with error while initializing the stage {cls_name}.")
                        exit(-1)
            # Append
            append_items = self._pipeline_patch.get_patch_items(mainline_id, StageOperationType.APPEND)
            for item in append_items:
                cls_name = item.stage_cls
                attribute = stage_kwargs.copy()
                attribute.update(self.parse_field(item.stage_attribute, self._variable_pool.variable_pool, cls_name))
                stage = self._create_pipeline_stage(cls_name, attribute)
                if stage != None:
                    pipeline.add_stage(stage)
                else:
                    logger.error(f"[ERROR] Pipeline Stage load with error while initializing the stage {cls_name}.")
                    exit(-1)
        pipeline.print()
        return pipeline
    
    def _create_pipeline_stage(self, cls_name : str, attributes : Dict) -> PipelineStage:
        if cls_name not in globals():
            logger.error(f"[ERROR] Stage {cls_name} is not supported.")
            return None
        cls = globals()[cls_name]
        init_params = inspect.signature(cls.__init__).parameters
        for name in attributes.keys():
            if name not in init_params.keys():
                logger.error(f"[ERROR] Attribute {name} does not exist in the pipeline stage {cls_name}.")
                return None
        params_not_existed = []
        for name, param in init_params.items():
            if name == "self":
                continue
            if name not in attributes.keys() and param.default is inspect.Parameter.empty:
                params_not_existed.append(name)
        if params_not_existed:
            logger.error(f"[ERROR] Attributes missing in initializing pipeline stage '{cls_name}'. Parameters '{','.join(params_not_existed)}' required.")
            return None
        stage = cls(**attributes)
        return stage

    def parse_field(self, field, context, cls_name):
        if isinstance(field, list):
            ret_field = []
            for element in field:
                ret_field.append(self.parse_field(element, context, cls_name))
            return ret_field
        elif isinstance(field, dict):
            ret_field = {}
            for key, value in field.items():
                new_key = self.parse_field(key, context, cls_name)
                new_value = self.parse_field(value, context, cls_name)
                ret_field[new_key] = new_value
            return ret_field
        elif isinstance(field, str):
            ret = re.sub(r'\${(.*?)}', lambda match : self.replace_field(match, context, cls_name), field)
            return self.parse_type(ret)
        return field
    
    def replace_field(self, match, context, cls_name):
        # __builtins__ will be added to context if name error happened
        copy_context = copy.deepcopy(context)
        expression = match.group(1)
        try :
            result = eval(expression, context)
            return str(result)
        except Exception as e:
            if type(e) == NameError:
                logger.error(f"[ERROR] You are using an undefined variable '{expression}' while initialzing stage {cls_name}.")
                logger.error(f"[ERROR] Present variables '{','.join(copy_context.keys())}'.")
                return expression
            logger.error(f"[ERROR] Error happened : {e}")
            return expression
    
    def parse_type(self, field):
        if re.match(r"^\d+$", field):
            return int(field)
        elif re.match(r"^\d+\.\d+$", field):
            return float(field)
        elif field.lower() in ["true", "false"]:
            return field.lower() == "true"
        elif field.startswith("[") and field.endswith("]"):
            return ast.literal_eval(field)
        else:
            return field