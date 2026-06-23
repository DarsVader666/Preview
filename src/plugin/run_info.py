from typing import List, Dict

# Automatically generate getter and setter methods based on the properties defined in the subclass.
class DataInfo:
    def __init_subclass__(cls):
        for attr in cls.__annotations__:
            def getter(self, attr=attr):
                return getattr(self, f"_{attr}")

            def setter(self, value, attr=attr):
                setattr(self, f"_{attr}", value)
                return self
            
            if not hasattr(cls, f"get_{attr}"):
                setattr(cls, f"get_{attr}", getter)
            if not hasattr(cls, f"{attr}"):
                setattr(cls, f"{attr}", setter)

    def __init__(self, **kwargs):
        for key in self.__annotations__:
            setattr(self, f"_{key}", kwargs.get(key, None))

    def __str__(self):
        values = [f"{key}={getattr(self, f'_{key}')}" for key in self.__annotations__]
        return f"{self.__class__.__name__}({', '.join(values)})"

class RunInfo(DataInfo):
    run_args : str
    app_env_dict : Dict[str, str]
    config_jq_expressions : Dict[str, str]
