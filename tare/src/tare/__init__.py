"""tare: measure a codebase over time, with zero configuration."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fact-tare")
except PackageNotFoundError:  # run from a source tree that is not installed
    __version__ = "0+unknown"
