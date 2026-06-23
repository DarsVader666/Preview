import threading

class Singleton(object):

    _instance_lock = threading.Lock()

    @staticmethod
    def instance(cls, *args, **kwargs):
        with Singleton._instance_lock:
            if not hasattr(Singleton, "_instance"):
                Singleton._instance = {}
            if cls not in Singleton._instance:
                instance = object.__new__(cls)
                instance.__init__(*args, **kwargs)
                Singleton._instance[cls] = instance
        return Singleton._instance[cls]
    
