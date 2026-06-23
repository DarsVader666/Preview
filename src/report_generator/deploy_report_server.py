#!/usr/bin/env python3
"""
deploy_report_server.py: Serve Hugo-based reports for Lepus Service.

This tool is designed to work with reports that have already been generated
by the Lepus Pipeline (file generation, compression, etc.). It focuses on:
  - Hugo site compilation
  - Report serving via nginx

Script location: src/report_generator/deploy_report_server.py

Usage:
  python src/report_generator/deploy_report_server.py build --report-path <path>
  python src/report_generator/deploy_report_server.py serve

Commands:
  build       Compile the Hugo site for the specified report path.
  serve       Launch the Hugo server or nginx for serving the report.
"""
from pathlib import Path
import shutil
import signal
import sys
import tempfile
from urllib.parse import urlparse

sys.path.append(str(Path(__file__).resolve().parent.parent))

import argparse
import json
import os
import subprocess
from report_generator.hugo_build_helper import HugoBuildHelper
from file_ops.file import *
from util.basic_utils import logger

# Embedded nginx config template
nginx_template = r'''
worker_processes  1;

error_log  stderr warn;
pid        {pid_path};

events {{
    worker_connections  1024;
}}

http {{
    include       {mime_types_path};
    default_type  application/octet-stream;
    access_log    off;
    sendfile        on;
    keepalive_timeout  65;

    server {{
        listen       {port};
        server_name  localhost;

        # Dynamic routing for lepus/report/<job_num>
        location ~ ^{report_baseurl_path}/(\d+)(/.*)?$ {{
            alias {service_output_file_entry}/service/$1/lepus_report/public$2;
            autoindex on;
        }}

        location / {{
            return 404;
        }}
    }}
}}
'''
CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'configs', 'env_config.json')

def generate_report(config, report_path: str) -> bool:
    """Verify report path exists and is ready for Hugo compilation.
    
    Note: File generation (compression, conversion, symlink creation) should be
    completed by the Lepus Pipeline before this function is called.
    
    Args:
        config: Configuration dictionary
        report_path: Path to the Hugo report site
        
    Returns:
        True if Hugo compilation was successful, False otherwise
    """
    if not os.path.exists(report_path):
        logger.error(f'[ERROR] Report path does not exist: {report_path}')
        return False
    
    hugo_bin = config.get('hugo_bin')
    if not hugo_bin:
        logger.error('[ERROR] "hugo_bin" not found in config.')
        return False
    
    logger.info(f'[INFO] Starting report build at {report_path}')
    result = HugoBuildHelper.run_hugo_build(hugo_bin, report_path)
    
    if result is None or result.returncode != 0:
        logger.error('[ERROR] Report build failed.')
        return False
    
    logger.info('[INFO] Report build completed successfully.')
    return True

def load_config():
    try:
        with open(CONFIG_PATH, 'r') as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"[ERROR] Failed to load config: {e}")
        sys.exit(1)

def fill_nginx_conf(report_baseurl, service_output_file_entry,
                    nginx_prefix='', conf_dir='/tmp'):
    # Extract values
    port = '8080'
    report_baseurl_path = '/lepus/report/'  # fallback default
    try:
        url = urlparse(report_baseurl)
        port = str(url.port or 8080)
        # Extract path, remove trailing slash if present
        if url.path:
            report_baseurl_path = url.path.rstrip('/')
    except Exception:
        pass
    # Substitute placeholders
    conf = nginx_template.format(
        port=port,
        report_baseurl_path=report_baseurl_path,
        service_output_file_entry=service_output_file_entry,
        mime_types_path=os.path.join(nginx_prefix, 'conf', 'mime.types'),
        pid_path=os.path.join(conf_dir, 'nginx.pid'),
    )
    return conf

def serve_report_with_nginx(report_baseurl, service_output_file_entry):
    nginx_bin = shutil.which("nginx")
    if not nginx_bin:
        logger.error('[ERROR] nginx binary not found in the environment.')
        raise RuntimeError('nginx binary not found in the environment')

    # Write conf to a temp directory to avoid permission issues when running
    # as a non-root user inside Docker.
    nginx_prefix = os.path.normpath(os.path.join(os.path.dirname(nginx_bin), '..'))
    conf_dir = tempfile.mkdtemp(prefix='nginx_')
    conf_file = os.path.join(conf_dir, 'nginx.conf')
    # Create subdirectories nginx expects under its prefix
    for subdir in ('logs', 'client_body_temp', 'proxy_temp', 'fastcgi_temp',
                   'uwsgi_temp', 'scgi_temp'):
        os.makedirs(os.path.join(conf_dir, subdir), exist_ok=True)

    def write_nginx_conf():
        with open(conf_file, 'w') as f:
            f.write(fill_nginx_conf(report_baseurl, service_output_file_entry,
                                    nginx_prefix=nginx_prefix, conf_dir=conf_dir))

    def terminate_nginx(nginx_proc):
        if nginx_proc and nginx_proc.poll() is None:
            # Try graceful quit
            try:
                subprocess.run([nginx_bin, '-p', conf_dir, '-c', os.path.abspath(conf_file), '-s', 'quit'], timeout=5)
            except Exception:
                pass
            # Fallback: terminate/kill
            for method in (nginx_proc.terminate, nginx_proc.kill):
                try:
                    method()
                    nginx_proc.wait(timeout=5)
                    break
                except Exception:
                    continue

    def setup_signal_handlers(nginx_proc):
        def handle_shutdown(signum, frame):
            logger.info(f"[INFO] Signal {signum} received. Stopping nginx...")
            terminate_nginx(nginx_proc)
            sys.exit(0)
        signal.signal(signal.SIGINT, handle_shutdown)
        if hasattr(signal, 'SIGTERM'):
            signal.signal(signal.SIGTERM, handle_shutdown)

    write_nginx_conf()
    nginx_proc = None
    try:
        cmd = [nginx_bin, '-p', conf_dir, '-e', 'stderr',
               '-c', os.path.abspath(conf_file), '-g', 'daemon off;']
        nginx_proc = subprocess.Popen(cmd)
        logger.info(f"[INFO] nginx started with PID {nginx_proc.pid}")
        setup_signal_handlers(nginx_proc)
        nginx_proc.wait()
        if nginx_proc.returncode != 0:
            logger.error(f"[ERROR] nginx exited with code {nginx_proc.returncode}")
    except Exception as e:
        logger.error(f"[ERROR] Failed to launch nginx: {e}")
        terminate_nginx(nginx_proc)
    finally:
        logger.info("[INFO] Ensuring nginx is stopped...")
        terminate_nginx(nginx_proc)

def main():
    parser = argparse.ArgumentParser(description='Serve Hugo-based reports for Lepus Service.')
    subparsers = parser.add_subparsers(dest='command', required=True)

    parser_build = subparsers.add_parser('build', help='Compile Hugo report')
    parser_build.add_argument('--report-path', required=True, help='Path to report (Hugo site)')

    parser_serve = subparsers.add_parser('serve', help='Serve report using nginx')

    args = parser.parse_args()

    config = load_config()

    if args.command == 'build':
        success = generate_report(config, args.report_path)
        if not success:
            sys.exit(1)
    elif args.command == 'serve':
        serve_report_with_nginx(config.get("report_baseurl", ""), config.get("output_file_entry", ""))
    else:
        parser.print_help()
        sys.exit(1)

if __name__ == '__main__':
    main()