"""RDT host core: read and write firmware variables and memory over a COM port or LAN.

The CLI and the GUI both sit on ``Target``; see ``rdt.target``.
"""

from .errors import (
    AccessRefused, BadReply, CommandRejected, CommandTimeout, ConfigError, DeviceError, LinkDown, LinkError,
    ElfMissing, ImageMismatch, McuSilent, MemoryOff, RdtError, SymbolError, WriteNotConfirmed, WriteRefused,
)
from .profile import Profile, Range
from .session import LinkState, Session
from .symbols import EnumValue, Location
from .target import ConnectionConfig, McuConfig, Target, TargetConfig
from .workspace import Tab, Watch, Workspace
from ._version import __version__

__all__ = [
    "AccessRefused", "BadReply", "CommandRejected", "CommandTimeout", "ConfigError", "ConnectionConfig",
    "DeviceError", "ElfMissing", "ImageMismatch", "LinkDown", "LinkError", "LinkState", "McuConfig", "McuSilent", "MemoryOff", "Profile", "Range",
    "RdtError", "Session", "SymbolError", "Target", "TargetConfig", "WriteNotConfirmed", "EnumValue", "Location",
    "WriteRefused", "Tab", "Watch", "Workspace",
]
