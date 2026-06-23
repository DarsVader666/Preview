from dataclasses import dataclass, field
from typing import Dict


@dataclass
class MergeRules:
    """Routing rules for CompositeFileBundle.

    file_rules maps a FilePattern.flag string to an execution_mode string.
    The execution_mode must match a key in the `bundles` dict passed to
    CompositeFileBundle.

    Keys MUST be set via ``SomeFilePatternEnum.MEMBER.value.flag`` references
    rather than raw string literals so that renames stay refactor-safe.
    """

    file_rules: Dict[str, str] = field(default_factory=dict)
