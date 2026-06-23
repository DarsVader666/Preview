from __future__ import annotations
import time
import uuid
from collections import deque
from task import *
from util.app_executor import *
from .pipeline_stages import *

class Pipeline:
    def __init__(self, task : Task, stage_varing : StageVaring, name=None):
        if name is None:
            if isinstance(task, TraceReplayTask):
                self._name = task.content.content_name
            elif isinstance(task, VulkanAppTask):
                self._name = task.vulkan_app.base_name
            else:
                self._name = uuid.uuid1(clock_seq=int(time.time() * 1000000))
        else:
            self._name = name
        self._task = task
        self._stage_varing = stage_varing
        self._pipeline_stages = deque()

    # Use class method to create pipeline
    @classmethod
    def create(cls, task : Task) -> Pipeline:
        return cls(task)

    def run(self):
        while self._pipeline_stages:
            stage = self._pipeline_stages.popleft()
            stage._stage_varing = self._stage_varing
            stage.run()
            self._stage_varing = stage._stage_varing
        return self._stage_varing

    def add_stage(self, pipeline_stage : PipelineStage):
        self._pipeline_stages.append(pipeline_stage)

    def print(self):
        logger.debug(f"[DEBUG] Pipeline with task '{self._task.get_name()}' is loaded.")
        logger.debug(f"[DEBUG] Pipeline '{self._name}' has {len(self._pipeline_stages)} stages.")
        for index in range(len(self._pipeline_stages)):
            logger.debug(f'[DEBUG] Stage {index + 1}: {self._pipeline_stages[index].name()}.')
