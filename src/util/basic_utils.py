import subprocess
import sys
import os
import logging
import shlex
import sys
import time
import shutil
import filecmp
import hashlib
import numpy as np
from PIL import Image

logger = logging.getLogger('lepus_logger')
logger.setLevel(logging.INFO)
logger.propagate = False

if logger.hasHandlers():
    logger.handlers.clear()

stdout_handler = logging.StreamHandler(sys.stdout)
stdout_handler.setLevel(logging.DEBUG)
stdout_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
stdout_handler.setFormatter(stdout_formatter)

stderr_handler = logging.StreamHandler(sys.stderr)
stderr_handler.setLevel(logging.ERROR)
stderr_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
stderr_handler.setFormatter(stderr_formatter)

logger.addHandler(stdout_handler)
logger.addHandler(stderr_handler)

if not logger.hasHandlers():
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter('%(asctime)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

def run_command(command, verbosity=True):
    command_str = shlex.join(command)
    if verbosity:
        logger.info(f'[COMMAND]: {command_str}')
    result = subprocess.run(command, text=True, capture_output=True)
    return result

def generate_devices_temp_gfxr(android_devices, gfxr_path):
        # Delete temp gfxr scripts remaining due to forced stop
        delete_temp_gfxr(gfxr_path, "*")
        for device in android_devices:
            generate_temp_gfxr(gfxr_path, device.serial)
    
def delete_devices_temp_gfxr(android_devices, gfxr_path):
    for device in android_devices:
        delete_temp_gfxr(gfxr_path, device.serial)

def generate_temp_gfxr(gfxr_path, device_serial):
    temp_script = os.path.join(os.path.dirname(gfxr_path), f"gfxrecon_{device_serial}.py")
    with open(gfxr_path, 'r') as file:
        script_content = file.read()
    modified_script_content = script_content.replace('adb install -g -t -r', f'adb -s {device_serial} install -g -t -r')
    modified_script_content = modified_script_content.replace('adb shell getprop', f'adb -s {device_serial} shell getprop')
    modified_script_content = modified_script_content.replace('adb shell am start', f'adb -s {device_serial} shell am start')
    modified_script_content = modified_script_content.replace('adb shell am force-stop', f'adb -s {device_serial} shell am force-stop')
    modified_script_content = modified_script_content.replace('adb push', f'adb -s {device_serial} push')
    with open(temp_script, 'w') as file:
        file.write(modified_script_content)
    logger.info(f"Generate temp gfxr script for {device_serial} at {temp_script}.")
    return temp_script

def delete_temp_gfxr(gfxr_path, device_serial):
    temp_script = os.path.join(os.path.dirname(gfxr_path), f"gfxrecon_{device_serial}.py")
    result = subprocess.run(['ls', temp_script], shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        result = subprocess.run(f'rm {temp_script}', shell=True)
        if result.returncode != 0:
            logger.info(f"[ERROR] Failed to remove gfxrecon_{device_serial}.py")
            return -1
    else:
        logger.info(f"<INFO> Temp script gfxrecon_{device_serial}.py was not existed")
    logger.info(f"Delete temp gfxr script for {device_serial} at {temp_script}.")
    return 0

def copy_file(source, destination):
    """
    copy file from source to destination
    """
    logger.info(f"[FILE COPY] file copy from {source} to {destination}")
    try:
        shutil.copy(source, destination)
        logger.info(f"[FILE COPY] copy done")
    except IOError as e:
        logger.info(f"[FILE COPY] copy failed, err: {e}")

def get_app_package_path(package_name, device_serial):
    result = subprocess.run(['adb', '-s', device_serial, 'shell', 'pm', 'list', 'packages', '-f', '|', 'grep', package_name], capture_output=True, text=True)
    if result.returncode != 0:
        logger.info(f"[ERROR] Failed to run command to found app package {package_name}")
        return None
    android_package_path = result.stdout.split(":")[1][:-(len(package_name) + 2)] if result.stdout else None
    return android_package_path

def install_app_package(package_path, device_serial):
    result = subprocess.run(['adb', '-s', device_serial, 'install', package_path])
    if result.returncode != 0:
        logger.info(f"[ERROR] Failed to install app package {package_path}")
        return -1
    return 0

def check_single_ppm(output_file, golden_file, suffix, pixel_diff_threshold, max_error_rate):
    output_ppm = output_file.replace(".bin", suffix)
    golden_ppm = golden_file.replace(".bin", suffix)
    if not os.path.exists(output_ppm) or not os.path.exists(golden_ppm):
        return False
    image1 = Image.open(output_ppm)
    image2 = Image.open(golden_ppm)
    img1_array = np.array(image1)
    img2_array = np.array(image2)
    if img1_array.shape != img2_array.shape:
        raise ValueError("Images do not have the same dimensions!")
    # Pixels are considered different if any RGB channel has a difference >= a constant threshold
    diff = np.any(np.abs(img1_array - img2_array) > pixel_diff_threshold, axis=-1)
    num_diff_pixels = np.sum(diff)
    total_pixels = img1_array.shape[0] * img1_array.shape[1]
    error_rate = (num_diff_pixels / total_pixels) * 100
    return error_rate <= max_error_rate

def check_app_md5(package_path, device_serial, check_md5):
    result = subprocess.run(['adb', '-s', device_serial, 'shell', 'md5sum', package_path], capture_output=True, text=True)
    if result.returncode != 0:
        logger.info(f"[ERROR] Failed to run command to get app package md5 {package_path}")
        return -1
    return result.stdout.split(" ")[0].__eq__(check_md5)

def check_ppm_golden_files(golden_file_entry, output_file_entry, content_information):
    try:
        golden_files = [file for file in os.listdir(golden_file_entry) if file.endswith('.bin')]
        output_files = [file for file in os.listdir(output_file_entry) if file.endswith('.bin')]
        if len(golden_files) != len(output_files):
            logger.info(f"golden files is {len(golden_files)}, output files is {len(output_files)}")
            return "fail"
        golden_files.sort()
        output_files.sort()
        if golden_files != output_files:
            logger.info(f"golden files and output files are not the same")
            return "fail"
        diff_picture_cnt = 0
        for golden_file, output_file in zip(golden_files, output_files):
            output_file = os.path.join(output_file_entry, output_file)
            golden_file = os.path.join(golden_file_entry, golden_file)
            if filecmp.cmp(output_file, golden_file):
                # check ppm file with no error tolerance, if has diff, fail
                if not check_single_ppm(output_file, golden_file, ".ppm", 0, 0):
                    logger.info(f"{output_file} and golden bin files are the same, but ppm files are different")
                    return "fail"
            else:
                # if not using the pixel_diff_threshold and max_error_rate, then check ppm file with error tolerance
                # plus file count threshold
                try:
                    max_error_rate = content_information["max_error_rate"]
                except KeyError:        
                    max_error_rate = 5
                try:
                    pixel_diff_threshold = content_information["pixel_diff_threshold"]
                except KeyError:   
                    pixel_diff_threshold = 25
                if not check_single_ppm(output_file, golden_file, ".ppm", pixel_diff_threshold, max_error_rate):
                    diff_picture_cnt += 1
        try:
            max_diff_image_rate = content_information["max_diff_image_rate"]
        except KeyError:
            max_diff_image_rate = 0         
        if len(golden_files) != 0 and diff_picture_cnt / len(golden_files) * 100 > max_diff_image_rate:
            logger.info(f"Diff picture rate is {diff_picture_cnt / len(golden_files) * 100}%, which is larger than {max_diff_image_rate}%")
            return "fail"
        return "pass"
    except Exception as e:
        logger.error(f"Exception in snapshot test: {e}")
        return "fail"

def calculate_md5(file_path):
    hash_md5 = hashlib.md5()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()
    except FileNotFoundError:
        logger.info(f"In calculate_md5: File not found: {file_path}")
        return None
    except Exception as e:
        logger.info(f"In calculate_md5: File: {file_path}, An error occurred: {e}")
        return None

def logger_center(content : str, total_length=80):
    if len(content) >= total_length:
        logger.info(f"[INFO] {content}")
    else:
        padding = (total_length - len(content)) // 2
        logger.info(f"[INFO] {'='*padding}{content}{'='*(total_length - len(content) - padding)}")