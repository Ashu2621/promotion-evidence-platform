from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("promotion-evidence-platform")
except PackageNotFoundError:
    __version__ = "0.7.0"
