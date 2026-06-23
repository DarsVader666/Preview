from enum import Enum
from typing import Dict, List, TYPE_CHECKING
from file_ops.file import *

if TYPE_CHECKING:
    from util.merge_rules import MergeRules

class FilePriority(Enum):
    REQUIRED = "required"
    WARNING = "warning"
    OPTIONAL = "optional"

class FilePattern:
    def __init__(self, pattern : str, flag : str = None):
        self._pattern = pattern
        self._flag = flag if flag else pattern

    @property
    def pattern(self):
        return self._pattern
    
    @property
    def flag(self):
        return self._flag
    
    @property
    def count(self):
        return self._pattern.count('*')
    
    def append(self, root : Directory) -> str:
        return root.join(self._pattern)

    def search(self, root : Directory) -> List[str]:
        return root.search(self._pattern)
    
    def fill(self, values : List[str]) -> str:
        wildcard_count = self.count
        if len(values) < wildcard_count:
            logger.error(f"[ERROR] Insufficient pattern values provided with pattern {self._pattern}.")
            exit(1)
        filled_pattern = self._pattern
        wildcard_positions = [i for i, c in enumerate(filled_pattern) if c == '*']
        filled_chars = list(filled_pattern)
        value_index = 0
        for pos in wildcard_positions:
            if value_index >= len(values):
                break
            value = values[value_index]
            if value != '*':
                filled_chars[pos] = str(value)
            value_index += 1
        return ''.join(filled_chars)


    def __eq__(self, other):
        return isinstance(other, FilePattern) and self._flag == other._flag and self._pattern == other._pattern

    def __hash__(self):
        return hash((self._pattern, self._flag))

class FileBundle:
    def __init__(self, bundle_entry : Directory, init_file_patterns : List[FilePattern]):
        if not isinstance(bundle_entry, Directory):
            logger.error(f"[ERROR] Bundle entry must be a Directory instance.")
        self._bundle_entry = bundle_entry
        self._file_bundle = self._init(init_file_patterns)

    @property
    def bundle(self):
        return self._file_bundle

    def _init(self, file_patterns : List[FilePattern]) -> Dict[FilePattern, List[GenericFile]]:
        file_bundle = {}
        for pattern in file_patterns:
            files = []
            file_paths = pattern.search(self._bundle_entry)
            for path in file_paths:
                files.append(GenericFile(path).cast())
            file_bundle[pattern] = files
        return file_bundle

    def get_bundle_entry(self) -> Directory:
        return self._bundle_entry

    def add_files(self, pattern : FilePattern, relative_path : str = "", verbosity : bool = False):
        search_directory = self.get_bundle_entry().openin(relative_path) if relative_path else self.get_bundle_entry()
        file_paths = pattern.search(search_directory)
        files = [GenericFile(path).cast() for path in file_paths]
        if verbosity and len(files) <= 0:
            logger.warning(f"[WARNING] Can not search any files in {self.get_bundle_entry().absolute_path} with pattern {pattern.pattern}")
        self._file_bundle[pattern] = files

    def remove_files(self, pattern : FilePattern):
        self._file_bundle.pop(pattern)

    def has_files(self, pattern : FilePattern) -> bool:
        return len(self.get_files(pattern)) > 0

    def get_files(self, pattern : FilePattern) -> List[GenericFile]:
        return self._file_bundle[pattern] if pattern in self._file_bundle else []
    
    def get_files_by_flag(self, flag : str) -> List[GenericFile]:
        for pattern in self._file_bundle.keys():
            if pattern.flag == flag:
                return self.get_files(pattern)
        return []
    
    def print(self):
        logger.info(f"[INFO] File bundle with bundle entry {self.get_bundle_entry().absolute_path}")
        for pattern, file_list in self._file_bundle.items():
            for file in file_list:
                logger.info(f"[INFO] Flag: {pattern.flag}, File {file.absolute_path}")

class CompositeFileBundle:
    """Transparent proxy over multiple FileBundles.

    Routes get_files() and get_files_by_flag() calls to the correct source
    bundle based on MergeRules.file_rules (FilePattern.flag → execution_mode).
    Falls back to the static_analyzer bundle for unrecognised flags.

    get_bundle_entry() returns the merged output directory, not any individual
    task workspace.
    """

    def __init__(
        self,
        bundles: Dict[str, "FileBundle"],
        rules: "MergeRules",
        merged_dir: Directory,
    ):
        """
        Args:
            bundles:    execution_mode → FileBundle mapping, e.g.
                        {"static_analyzer": static_bundle, "layer": layer_bundle}
            rules:      MergeRules instance with file_rules and device_source.
            merged_dir: The merged report output directory returned by get_bundle_entry().
        """
        self._bundles = bundles
        self._rules = rules
        self._merged_dir = merged_dir

    def get_bundle_entry(self) -> Directory:
        return self._merged_dir

    def get_files(self, pattern: FilePattern) -> List[GenericFile]:
        return self._resolve_bundle(pattern.flag).get_files(pattern)

    def has_files(self, pattern: FilePattern) -> bool:
        return bool(self.get_files(pattern))

    def get_files_by_flag(self, flag: str) -> List[GenericFile]:
        return self._resolve_bundle(flag).get_files_by_flag(flag)

    def add_files(self, pattern: FilePattern, relative_path: str = "", verbosity: bool = False):
        self._primary_bundle().add_files(pattern, relative_path, verbosity)

    def remove_files(self, pattern: FilePattern):
        self._primary_bundle().remove_files(pattern)

    @property
    def bundle(self) -> Dict:
        return self._primary_bundle().bundle

    def print(self):
        self._primary_bundle().print()

    def _resolve_bundle(self, flag: str) -> "FileBundle":
        execution_mode = self._rules.file_rules.get(flag)
        if execution_mode and execution_mode in self._bundles:
            return self._bundles[execution_mode]
        return self._primary_bundle()

    def _primary_bundle(self) -> "FileBundle":
        return self._bundles.get("static_analyzer") or next(iter(self._bundles.values()))
