from util.basic_utils import logger
import json

class ConfigParser:
    def __init__(self, config_file_path):
        self.config_file_path = config_file_path
        self.__config = self.__read_config()

    def get_value(self, key):
        return self.__config[key]

    def __read_config(self):
        try:
            with open(self.config_file_path, 'r') as config_file:
                config = json.load(config_file)
            return config
        except FileNotFoundError:
            logger.error(f"Config file not found: {self.config_file_path}")
            raise
        except json.JSONDecodeError:
            logger.error(f"Error decoding JSON from config file: {self.config_file_path}")
            raise