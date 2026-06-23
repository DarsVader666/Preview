from __future__ import annotations
import shlex
from typing import List
from collections import deque

class AppArgument:
    def __init__(self, args : str, key_alias_list=[()]):
        self._app_args = {}
        self.key_alias_list = key_alias_list
        if args:
            self.parse_args(args)

    def parse_args(self, args : str):
        args_deque = deque(args.split(' '))
        key, value = "", []
        while args_deque:
            arg = args_deque.popleft()
            if arg.startswith('-') or arg.startswith('--'):
                if key:
                    self._app_args[self._get_arg_key(key)] = shlex.join(value)
                    key, value = "", []
                key = arg
                continue
            value.append(arg)
        self._app_args[self._get_arg_key(key)] = shlex.join(value)
    
    def copy(self):
        app_argument = AppArgument(self._app_args, self.key_alias_list)
        app_argument._app_args = self._app_args.copy()
        return app_argument
    
    def format(self):
        args_arr = [item for key, value in self._app_args.items() for item in (key[0], value)]
        # Filter empty string
        return ' '.join([arg for arg in args_arr if arg])

    def update(self, app_args : AppArgument):
        self._app_args.update(app_args._app_args)

    def exclude(self, app_args : AppArgument):
        for key in app_args._app_args.keys():
            self._app_args.pop(key)

    def remove(self, key):
        arg_key = self._get_arg_key(key)
        self._app_args.pop(arg_key)
    
    def _get_arg_key(self, key):
        return tuple(next((key_alias for key_alias in self.key_alias_list if key in key_alias), (key,)))
    
    def __getitem__(self, index):
        return next((value for key, value in self._app_args.items() if index in key), None)
    
    def __setitem__(self, index, value):
        arg_key = self._get_arg_key(index)
        self._app_args[arg_key] = str(value)