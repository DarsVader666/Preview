from __future__ import annotations
import threading
import traceback
from collections import deque
from util.device_manager import *
from util.run_record_writer import MetadataWriter
from pipeline.pipeline_factory import *
from pipeline.pipeline import *
from .task import *
from .task_factory import *

# Golden file entry is not None to verify the test result
class TaskManager:
    def __init__(self, init_task_factory : TaskFactory):
        self._task_queue = deque() # Thread Unsaved
        self._task_outputs = []    # Thread Unsaved
        self._thread_lock = threading.Lock()
        self.__running_threads = {}
        self._device_manager = DeviceManager.instance(DeviceManager)
        self._init_task(init_task_factory)

    def run(self, ai_enabled: bool) -> List[ResultPacket]:
        task_count = 0
        while True:
            if self._task_queue:
                with self._thread_lock:
                    task_count += 1
                    task : Task= self._task_queue.popleft()
                    task.enable_ai(ai_enabled)
                    logger_center(f"Waiting for device....")
                    logger_center(f"Task Index : {task_count}. Task remain : {len(self._task_queue)}.")
                while True:
                    result = self.__dispatch_task(task) 
                    time.sleep(1)
                    if result:
                        break
            if not self._task_queue and self._device_manager.is_all_device_idle():
                logger_center("Waiting for all devices finished...")
                for thread in self.__running_threads.values():
                    thread.join()
                if self._task_queue:
                    continue
                logger_center("All task finish.")
                break
            time.sleep(1)
        return self._task_outputs

    # TODO last result input
    def _init_task(self, task_factroy : TaskFactory):
        for task in task_factroy.create(None):
            content_name = getattr(task.content, "content_name", "UnknownContent")
            if not self._device_manager._device_pool.get(task.platform.value):
                # Unable to process on this platform and discard the task
                logger.error(f"[ERROR] No devices exist for platform {task.platform.name}, Discarding {task.platform.name} task with content: {content_name}")
                continue
            self._task_queue.append(task)

    def __dispatch_task(self, task : Task):
        is_rtp_task = self.__is_rtp_task(task)
        idle_device = self._device_manager.find_idle_device(task.platform, is_rtp_task)
        content_name = getattr(task.content, "content_name", "UnknownContent")
        if idle_device is None and is_rtp_task:
            # Check if there are devices that support RTP at all
            rtp_devices = [
                d for d in self._device_manager._device_pool.get(task.platform.value, {}).values()
                if d.supports_rtp
            ]
            if not rtp_devices:
                logger.info(f"[INFO] No RTP-capable devices exist for platform {task.platform.name}, Discarding task with content: {content_name}")
                # Unable to process RTP task, discard the task (not appending back to the queue)
            else:
                logger.info(f"[INFO] RTP devices exist but are currently busy.")
                self._task_queue.append(task) # Append the task to the end of the queue and try again later
            return True

        if idle_device is None:
            return False
        if isinstance(task, TraceReplayTask):
            logger.info(f'[INFO] Task of Content {task.content.content_name} will be dispatched to device@{idle_device.get_unique_id()}.')
            if isinstance(idle_device, AndroidDevice):
                try:
                    self._device_manager.ensure_android_app_ready(idle_device, task.vulkan_app.absolute_path)
                except Exception as e:
                    self.__record_dispatch_failure(task, e)
                    return True
        if isinstance(task, VulkanAppTask):
            logger.info(f'[INFO] Task of Vulkan app {task.vulkan_app.base_name} will be dispatched to device@{idle_device.get_unique_id()}.')
        if isinstance(idle_device, AndroidDevice):
            if isinstance(task, TraceReplayTask):
                file_manager = FileManager.instance(FileManager)
                idle_device.workspace = file_manager.get_remote_workspace(REMOTE_WORKSPACE_FOLDER, file_manager.get_remote_app_home_path(task.vulkan_app))
                idle_device.clean_workspace()
                file_manager.prepare_android_workspace(idle_device)
            elif isinstance(task, VulkanAppTask):
                file_manager = FileManager.instance(FileManager)
                idle_device.workspace = file_manager.get_remote_workspace("tmp", REMOTE_ANDROID_ROOT_HOME_ENTRY)
                idle_device.clean_workspace()
                file_manager.prepare_android_workspace(idle_device)
        if isinstance(idle_device, ARM64Device) and isinstance(task, TraceReplayTask):
            file_manager = FileManager.instance(FileManager)
            idle_device.workspace = file_manager.get_remote_workspace(REMOTE_WORKSPACE_FOLDER, REMOTE_ARM64_HOME_ENTRY)
            idle_device.clean_workspace()
            file_manager.prepare_arm64_workspace(idle_device)
        task.dispatch_device(idle_device)
        factory = PipelineFactory(task, task.pipeline_description)
        remote_workspace = idle_device.workspace if not isinstance(idle_device, X64Device) else None
        factory.fill_variable_pool(remote_workspace)
        pipeline = factory.create()
        task_packet = TaskPacket(task, pipeline, self._thread_lock, self._task_queue, self._task_outputs)
        thread = threading.Thread(target=idle_device.run_task, kwargs={"task_packet":task_packet})
        self.__running_threads[idle_device.get_unique_id()] = thread
        thread.start()
        logger_center(f"Task dispatching successfully")
        logger_center(f"Task Plugin : {' + '.join([plugin.get_plugin_name() for plugin in task.get_plugins()])}")
        logger_center(f"Task Name : {task.get_name()}")
        logger_center(f"Dispatching device : {idle_device.get_unique_id()}")
        return True

    def __record_dispatch_failure(self, task: Task, exception: Exception):
        result_packet = ResultPacket(task, None)
        result_packet.exception = exception
        result_packet.format_exc = traceback.format_exc()
        result_packet.print()
        with self._thread_lock:
            self._task_outputs.append(result_packet)
        MetadataWriter.instance(MetadataWriter).append_task(result_packet)
        logger.error(f"[ERROR] Failed before dispatching task. Exception {exception}.")
        logger.error(f"[ERROR] Error information {result_packet.format_exc}.")
    
    def __is_rtp_task(self, task: Task) -> bool:
        # Check if the task is fully static
        # If so, there is no need for any device and should not be limited by RTP capability
        is_static_task = True
        for plugin in task.run_info_dict.keys():
            if not plugin.is_static_support():
                is_static_task = False 
                break
        return isinstance(task, TraceReplayTask) and task.content.is_rq_or_rtp() and not is_static_task
