from importlib.metadata import version


def answer():
    return int(version("packaging").split(".")[0])
