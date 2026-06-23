import tarfile
from file_ops.file_bundle import *
from file_ops.file_manager import *

class FileGenerator:
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle):
        self._src_bundle = src_bundle
        self._dst_patterns = dst_patterns
        self._dst_bundle = dst_bundle
    
    def generate(self):
        pass

    def pack(self):
        for pattern in self._dst_patterns:
            self._dst_bundle.add_files(pattern, verbosity=True)

class ShaderCompressor(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, output_bundle : FileBundle = None):
        self._output_bundle = output_bundle if output_bundle is not None else src_bundle
        super().__init__(src_bundle, [CoreAnalyzerFilePattern.SHADER_TAR.value], self._output_bundle)
    
    def generate(self):
        shader_tar_path = CoreAnalyzerFilePattern.SHADER_TAR.value.fill([f"{self._output_bundle.get_bundle_entry().absolute_path}/"])
        try:
            with tarfile.open(shader_tar_path, "w:gz") as tar:
                for shader in self._src_bundle.get_files(CoreAnalyzerFilePattern.SHADER.value):
                    tar.add(shader.absolute_path, arcname=shader.get_file_name())
        except Exception as e:
            logger.error(f"[ERROR] Failed to create shader tar file: {e}")
        
class PPMConvertor(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, thumbnail : bool = True, output_bundle : FileBundle = None):
        self._pattern = CoreAnalyzerFilePattern.THUMBNAILS.value if thumbnail else CoreAnalyzerFilePattern.SNAPSHOT.value
        self._output_bundle = output_bundle if output_bundle is not None else src_bundle
        super().__init__(src_bundle, [self._pattern], self._output_bundle)
        self._thumbnail = thumbnail
        
    def generate(self):
        output_entry = Directory(self._output_bundle.get_bundle_entry().join(self._pattern.flag))
        if not output_entry.exist():
            output_entry.create()
        for snapshot in self._src_bundle.get_files(ImageSnapshotFilePattern.PPM_SNAPSHOT.value):
            if isinstance(snapshot, PPMImage):
                png_dst = self._pattern.fill([f"{self._output_bundle.get_bundle_entry().absolute_path}/", snapshot.base_name])
                snapshot.to_png(png_dst, thumbnail=self._thumbnail)
            else:
                logger.warning(f"[WARNING] Invalid PPM file {snapshot.absolute_path} detection is handled within the file bundle.")
    
class SymlinkGenerator(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, src_patterns : List[FilePattern] = []):
        super().__init__(src_bundle, dst_patterns, dst_bundle)
        self._src_patterns = src_patterns
    
    def valid_patterns(self) -> bool:
        return len(self._src_patterns) == len(self._dst_patterns)

    def generate(self):
        if not self.valid_patterns():
            logger.error("[ERROR] The length of src patterns and dst patterns is differenet.")
            exit(1)
        for src_pattern, dst_pattern in zip(self._src_patterns, self._dst_patterns):
            if dst_pattern.count < 1:
                logger.error(f"[ERROR] At least one wildcard (*) in the dst pattern {dst_pattern.pattern}.")
                exit(1)
            files = self._src_bundle.get_files(src_pattern)
            for file in files:
                fill_values = [f"{self._dst_bundle.get_bundle_entry().absolute_path}/"]
                fill_values += ["*"] * (dst_pattern.count - 1)
                dst_dir = os.path.dirname(dst_pattern.fill(fill_values))
                file.to_symlink(os.path.join(dst_dir, file.get_file_name()))

class GoldenCopyGenerator(FileGenerator):
    def __init__(self, src_bundle : FileBundle, dst_patterns : List[FilePattern], dst_bundle : FileBundle, src_patterns : List[FilePattern] = []):
        super().__init__(src_bundle, dst_patterns, dst_bundle)
        self._src_patterns = src_patterns
    
    def valid_patterns(self) -> bool:
        return len(self._src_patterns) == len(self._dst_patterns)

    def generate(self):
        if not self.valid_patterns():
            logger.error("[ERROR] The length of src patterns and dst patterns is differenet.")
            exit(1)
        for src_pattern, dst_pattern in zip(self._src_patterns, self._dst_patterns):
            if dst_pattern.count < 1:
                logger.error(f"[ERROR] At least one wildcard (*) in the dst pattern {dst_pattern.pattern}.")
                exit(1)
            files = self._src_bundle.get_files(src_pattern)
            for file in files:
                fill_values = [f"{self._dst_bundle.get_bundle_entry().absolute_path}/"]
                fill_values += ["*"] * (dst_pattern.count - 1)
                dst_dir = os.path.dirname(dst_pattern.fill(fill_values))
                file.copy_to(os.path.join(dst_dir, f"golden_{file.get_file_name()}"))
