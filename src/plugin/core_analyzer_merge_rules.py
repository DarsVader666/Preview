from plugin.core_analyzer import CoreAnalyzerFilePattern
from plugin.image_snapshot import ImageSnapshotFilePattern
from util.merge_rules import MergeRules

_C = CoreAnalyzerFilePattern
_I = ImageSnapshotFilePattern

# Task-level file routing rules used by ReportMerger when re-creating
# RpResultDataParser for the merged report.
#
# Only patterns consumed by RpResultDataParser are listed here:
#   RP_GRAPH / SHADER  → static_analyzer (authoritative structural data)
#   PPM_SNAPSHOT       → layer           (visual captures from ImageSnapshot)
#
# All other file patterns (footprint, thumbnails, dep graphs, logs, configs)
# are resolved by the merged report_bundle (FileBundle) directly — they are
# either copied from the static Hugo project or overlaid from the layer Hugo
# project's static/ directory.  CompositeFileBundle is never consulted for
# those patterns.
CORE_ANALYZER_STATIC_LAYER = MergeRules(
    file_rules={
        _C.RP_GRAPH.value.flag:       "static_analyzer",
        _C.SHADER.value.flag:         "static_analyzer",
        _I.PPM_SNAPSHOT.value.flag:   "layer",
    },
)
