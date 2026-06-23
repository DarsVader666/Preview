from util.task import *
from util.content import *

class ReportItemBuilder:
    def __init__(self, task : Task):
        self._task = task

    def lepus_config(self, config : LogFile):
        self._lepus_config = config
        return self
    
    def build(self):
        report_item = {}
        for attribute in dir(self):
            if not attribute.startswith('__'):
                value = getattr(self, attribute)
                report_item[attribute.lstrip('_')] = value
        return report_item