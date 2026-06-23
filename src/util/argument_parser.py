import argparse
from util.constants import *

class LepusArgumentParser:
    def __init__(self, service_home_path : str, description : str):
        self._service_home_path = service_home_path
        self._description = description
        self._args = {}
        self._parse_args()

    def _parse_extra_args(self, parser : argparse.ArgumentParser):
        pass

    def _finalize_args(self, org_args):
        pass

    def _parse_args(self):
        parser = argparse.ArgumentParser(description=self._description)
        parser.add_argument('--build-number', required=True, type=int, help='Build number to create a unique folder for output.')
        parser.add_argument('--devices', default=[], type=str, nargs='+', help='The USB port (eg. usb:1-2) or secure android id (eg. 11668a647f7d1dc6) or IP address with port number (eg. 10.168.172.81:5555) of devices participated in the job.')
        self._parse_extra_args(parser)
        org_args = parser.parse_args()
        self._args = vars(org_args)
        self._finalize_args(org_args)

    def __getitem__(self, index):
        return self._args[index]
    
    def __setitem__(self, index, value):
        self._args[index] = value