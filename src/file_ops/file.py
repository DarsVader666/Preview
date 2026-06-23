from __future__ import annotations
import os
import json
import gzip
import shutil
import subprocess
import glob
from PIL import Image
from util.basic_utils import logger, run_command
from util.constants import *

class GenericFile:
    def __init__(self, absolute_path : str, ignore_infer=False):
        self.absolute_path = absolute_path
        self.base_name = self.get_file_name_without_suffix()
        self.type = self._get_file_type() if not ignore_infer else FileType.UNKNOWN

    def get_path(self):
        return self.absolute_path
    
    def get_parent_dir(self):
        return os.path.dirname(self.absolute_path)
    
    def get_file_name(self):
        return os.path.basename(self.absolute_path)
    
    def get_file_name_without_suffix(self):
        return os.path.basename(os.path.splitext(self.absolute_path)[0])

    def exist(self):
        return os.path.exists(self.absolute_path)
    
    def move(self, dest : str):
        dest_resource = GenericFile(dest)
        if self.type != dest_resource.type:
            logger.info("[INFO] Move a resource by changing its type.")
        shutil.move(self.absolute_path, dest)
        return dest_resource
    
    def copy_to(self, dest):
        dest_resource = GenericFile(dest)
        if dest_resource.type != self.type:
            logger.info("[INFO] Copy a resource by changing its type.")
        shutil.copy(self.absolute_path, dest)
        return dest_resource

    def remove(self):
        os.remove(self.absolute_path)
    
    def create(self, recursive=False):
        pass

    def cast(self): 
        type_map = {
            FileType.JSON: JsonFile,
            FileType.GZ: GZFile,
            FileType.DIR: Directory,
            FileType.LOG: LogFile,
            FileType.PNG: PNGImage,
            FileType.SVG: SVGImage,
            FileType.PPM: PPMImage,
            FileType.SYMLINK: Symlink,
        }
        cls = type_map.get(self.type)
        if cls:
            instance = cls(self.absolute_path)
            # For GZFile, call its cast() to get the actual file type (e.g., JsonFile)
            if self.type == FileType.GZ:
                return instance.cast()
            return instance
        return self

    def to_symlink(self, dst_path : str) -> Symlink:
        link = Symlink(dst_path).create(self, recursive=True)
        return link

    def _get_file_type(self):
        if os.path.isdir(self.absolute_path):
            return FileType.DIR
        suffix = os.path.splitext(self.absolute_path)[1].lstrip('.')
        if suffix == "py":
            return FileType.PYTHON
        type = FileType.get_file_type(suffix)
        if type == FileType.UNKNOWN and os.path.isfile(self.absolute_path) and os.access(self.absolute_path, os.X_OK):
            return FileType.EXE
        else:
            return type
    
class GZFile(GenericFile):
    def __init__(self, path):
        super().__init__(path)
    
    def _get_file_type(self):
        return FileType.GZ
    
    def read_text(self, encoding='utf-8'):
        """Read decompressed text content from gzip file"""
        if not self.exist():
            return None
        try:
            with gzip.open(self.absolute_path, 'rt', encoding=encoding) as f:
                return f.read()
        except Exception as e:
            logger.error(f"[ERROR] Failed to decompress gzip file '{self.absolute_path}': {e}")
            return None
    
    def write_text(self, content, encoding='utf-8'):
        """Write content to gzip file with compression"""
        try:
            with gzip.open(self.absolute_path, 'wt', encoding=encoding) as f:
                f.write(content)
        except Exception as e:
            logger.error(f"[ERROR] Failed to write gzip file '{self.absolute_path}': {e}")
    
    def cast(self):
        # Remove .gz suffix to get original file name
        if not self.absolute_path.endswith('.gz'):
            logger.warning(f"[WARNING] GZFile cast called on non-.gz file: {self.absolute_path}")
            return self
        
        # Get the path without .gz extension
        original_path = self.absolute_path[:-3]
        
        # Infer the file type from the original filename
        original_suffix = os.path.splitext(original_path)[1].lstrip('.')
        original_type = FileType.get_file_type(original_suffix)
        
        # Only handle JSON files for now, can be extended for other types
        if original_type == FileType.JSON:
            # Directly create JsonFile instance without calling its __init__
            # to avoid the type mismatch warning
            json_file = object.__new__(JsonFile)
            json_file.absolute_path = self.absolute_path
            json_file.base_name = self.base_name
            json_file.type = FileType.JSON
            json_file._gz_wrapper = self
            json_file.content = json_file._parse_json_file()
            return json_file
        
        # For other file types, return self as GZFile
        return self

class JsonFile(GenericFile):
    def __init__(self, path):
        self._gz_wrapper = None
        super().__init__(path)
        self.content = self._parse_json_file()
    
    def create(self, recursive=False):
        if recursive:
            os.makedirs(os.path.dirname(self.absolute_path), exist_ok=True)
        
        # Check if there's a GZFile wrapper
        if self._gz_wrapper is not None:
            # Create empty gzip compressed JSON file
            self._gz_wrapper.write_text('{}')
        else:
            # Regular JSON file
            run_command(['touch', self.absolute_path], verbosity=False)

    def create_from(self, src : JsonFile, recursive=False):
        self.create(recursive)
        if not src.exist():
            logger.warning(f"[WARNING] Can not copy json content from {src.absolute_path}.")
            return
        self._modify_json_file(src.content)

    def _get_file_type(self):
        self.type = super()._get_file_type()
        if self.type != FileType.JSON:
            logger.warning(f"[WARNING] Initialize a JSON resource {self.absolute_path} with a wrong file type {self.type.value}.")

    def _parse_json_file(self):
        content = {}
        if self.exist():
            try:
                # Check if there's a GZFile wrapper
                if self._gz_wrapper is not None:
                    # Read decompressed content through GZFile
                    json_text = self._gz_wrapper.read_text()
                    if json_text:
                        content = json.loads(json_text)
                else:
                    # Regular JSON file
                    with open(self.absolute_path, 'r', encoding='utf-8') as file:
                        content = json.load(file)
            except Exception as e:
                logger.error(f"[ERROR] Failed to parse JSON file '{self.absolute_path}': {e}")
        return content
        
    def _modify_json_file(self, content : str):
        # Check if there's a GZFile wrapper
        if self._gz_wrapper is not None:
            # Write compressed content through GZFile
            json_text = json.dumps(content, indent=4)
            self._gz_wrapper.write_text(json_text)
        else:
            # Regular JSON file
            with open(self.absolute_path, 'w', encoding='utf-8') as file:
                json.dump(content, file, indent=4)
        self.content = self._parse_json_file()

    def __getitem__(self, index):
        return self.content[index]

class Directory(GenericFile):
    def __init__(self, path):
        super().__init__(path)
    
    def copy_to(self, dest):
        dest_resource = Directory(dest)
        shutil.copytree(self.absolute_path, dest)
        return dest_resource
    
    def create(self, recursive=False):
        if os.path.isfile(self.absolute_path):
            logger.error(f"[ERROR] Create a Directory error. Resource {self.absolute_path} already exist and is a file.")
            return
        os.makedirs(self.absolute_path, exist_ok=True)
    
    def join(self, relative_path : str):
        return os.path.join(self.absolute_path, relative_path)
    
    def search(self, pattern : str):
        return glob.glob(self.join(pattern))
    
    # Make sure that the target file is only one copy in this directory
    def exact_serach(self, relative_path : str):
        files = glob.glob(self.join(relative_path))
        if len(files) > 1:
            logger.error(f"[ERROR] More than one file with pattern {relative_path} in directory {self.absolute_path}.")
            return None
        if len(files) < 1:
            logger.error(f"[ERROR] Can not search file with pattern {relative_path} in directory {self.absolute_path}.")
            return None 
        return files[0]
    
    def openin(self, relative_path : str):
        return Directory(self.join(relative_path))
    
    def _get_file_type(self):
        if os.path.isfile(self.absolute_path):
            logger.warning(f"[WARNING] Initialize a Directory resource with a wrong file type {self.absolute_path}.")
        return FileType.DIR

class LogFile(GenericFile):
    def __init__(self, path):
        super().__init__(path)
    
    def create(self, recursive=False):
        if os.path.exists(self.absolute_path):
            logger.warning(f"[WARNING] Create a log file error. Resource {self.absolute_path} already exist.")
            return
        if recursive:
            os.makedirs(os.path.dirname(self.absolute_path), exist_ok=True)
        subprocess.run(['touch', self.absolute_path], text=True, capture_output=True)
    
    def _get_file_type(self):
        basename = os.path.basename(self.absolute_path)
        if basename.endswith(".log"):
            return FileType.LOG
        logger.warning(f"[WARNING] Initialize a log resource with a wrong file type {self.absolute_path}.")
        return FileType.UNKNOWN
    
    def append(self, content : str):
         with open(self.absolute_path, 'a') as file:
            file.write(content)
    
    def overwirte(self, content : str):
        with open(self.absolute_path, 'w') as file:
            file.write(content)

class PNGImage(GenericFile):
    def __init__(self, path):
        super().__init__(path)

    def _get_file_type(self):
        basename = os.path.basename(self.absolute_path)
        if basename.endswith(".png"):
            return FileType.PNG
        logger.warning(f"[WARNING] Initialize a png resource with a wrong file type {self.absolute_path}.")
        return FileType.UNKNOWN

class SVGImage(GenericFile):
    def __init__(self, path):
        super().__init__(path)

    def _get_file_type(self):
        basename = os.path.basename(self.absolute_path)
        if basename.endswith(".svg"):
            return FileType.SVG
        logger.warning(f"[WARNING] Initialize a svg resource with a wrong file type {self.absolute_path}.")
        return FileType.UNKNOWN

class PPMImage(GenericFile):
    def __init__(self, path):
        super().__init__(path)
    
    def _get_file_type(self):
        basename = os.path.basename(self.absolute_path)
        if basename.endswith(".ppm"):
            return FileType.PPM
        logger.warning(f"[WARNING] Initialize a ppm resource with a wrong file type {self.absolute_path}.")
        return FileType.UNKNOWN
    
    """Open an image and save as PNG, optionally as a thumbnail. Handles exceptions gracefully."""
    def to_png(self, dst : str, thumbnail : bool = False, size=(200, 200)) -> PNGImage:
        png = PNGImage(dst)
        try:
            with Image.open(self.absolute_path) as img:
                if thumbnail:
                    img.thumbnail(size)
                img.save(png.absolute_path, 'PNG')
        except Exception as e:
            logger.error(f"[ERROR] Failed to process image '{self.absolute_path}': {e}")
        return png

class Symlink(GenericFile):
    def __init__(self, path):
        super().__init__(path)

    def _get_file_type(self):
        return FileType.SYMLINK
    
    def exist(self):
        return os.path.islink(self.absolute_path)
    
    def create(self, src : GenericFile, recursive=False):
        if os.path.islink(self.absolute_path):
            logger.warning(f"[WARNING] Create a symlink error. Resource {self.absolute_path} already exist.")
            return
        if recursive:
            os.makedirs(os.path.dirname(self.absolute_path), exist_ok=True)
        try: 
            os.symlink(src.absolute_path, self.absolute_path)
        except Exception as e:
            logger.error(f"[ERROR] Failed to create symlink from '{src}' to '{self.absolute_path}': {e}")