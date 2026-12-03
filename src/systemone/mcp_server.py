from jev_brain.legacy import mcp as main
from jev_brain.mcp_server import (
    DEFAULT_PROTOCOL, DEFAULT_URL, INSTRUCTIONS, MAX_LINE_CHARS, SUPPORTED_PROTOCOLS,
    TOOLS, handle, serve_stdio,
)

__all__ = [
    "DEFAULT_PROTOCOL", "DEFAULT_URL", "INSTRUCTIONS", "MAX_LINE_CHARS", "SUPPORTED_PROTOCOLS",
    "TOOLS", "handle", "main", "serve_stdio",
]

if __name__ == "__main__":
    main()
