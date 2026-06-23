from enum import Enum
from file_ops.file_bundle import *

HUGO_DIR_NAME = "lepus_report"

class HugoFilePattern(Enum):
    STATIC_FILES = FilePattern("*static/*", "static")
    CONTENT_FILES = FilePattern("*content/*", "content")