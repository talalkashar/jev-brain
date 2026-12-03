# Connect a local MCP client

Install the CLI in a virtual environment as shown in the [README](../README.md#install-the-cli). In a terminal, start the mock and leave it running.

```sh
.venv/bin/jev-brain serve --mock
```

In Windows PowerShell, start the mock with `.\.venv\Scripts\jev-brain.exe serve --mock`.

The client starts a separate stdio process, `jev-brain-mcp`. Its `health` and `decide` tools call the mock at `http://127.0.0.1:18100`. The `use` tool handles desktop requests locally and requires the same consent for input as the CLI. Use the installed executable's **absolute path** so a client opened from the Dock can find it.

Before adding a server, check the client's active project and user configurations. Look for `systemone` and `jev-brain`, and check custom names for commands or wrappers that launch `systemone-mcp`, `jev-brain-mcp`, or their Python modules (`systemone.mcp_server` and `jev_brain.mcp_server`). Check the client’s server and tool permission rules too, including rules keyed to the old name.

If you find a registration, keep its name, enabled or disabled state, tool restrictions and other settings. If its executable moved, update only the executable path in that registration or its launcher. Keep a disabled registration disabled. Use the fresh-install snippets below only after confirming that the server has no existing registration or policy that would be bypassed by adding one.

### Claude Code and Cursor

**Fresh installation.** From the checkout, run the command for your shell in a second terminal. Claude Code supports project-level `.mcp.json` and Cursor supports `.cursor/mcp.json`. Merge the printed entry into `mcpServers`, preserving any sibling servers and other settings. Keep machine-specific paths out of shared configs.

**macOS and Linux**

```sh
.venv/bin/python -c 'import json, sysconfig
from pathlib import Path
exe = Path(sysconfig.get_path("scripts")) / "jev-brain-mcp"
entry = {"type": "stdio", "command": str(exe), "args": []}
print(json.dumps({"mcpServers": {"jev-brain": entry}}, indent=2))'
```

**Windows PowerShell**

```powershell
@'
import json, sysconfig
from pathlib import Path
exe = Path(sysconfig.get_path("scripts")) / "jev-brain-mcp.exe"
entry = {"type": "stdio", "command": str(exe), "args": []}
print(json.dumps({"mcpServers": {"jev-brain": entry}}, indent=2))
'@ | .\.venv\Scripts\python.exe -
```

### Codex

**Fresh installation.** From the checkout, run the command for your shell. Add the printed table to your Codex `config.toml`, preserving its other tables and settings.

**macOS and Linux**

```sh
.venv/bin/python -c 'import json, sysconfig
from pathlib import Path
exe = Path(sysconfig.get_path("scripts")) / "jev-brain-mcp"
print("[mcp_servers.jev-brain]")
print("command =", json.dumps(str(exe), ensure_ascii=False))
print("args = []")'
```

**Windows PowerShell**

```powershell
@'
import json, sysconfig
from pathlib import Path
exe = Path(sysconfig.get_path("scripts")) / "jev-brain-mcp.exe"
print("[mcp_servers.jev-brain]")
print("command =", json.dumps(str(exe), ensure_ascii=False))
print("args = []")
'@ | .\.venv\Scripts\python.exe -
```

### Verify the connection

For an enabled registration that permits `health`, reload the client, list this server's tools and call `health` with `{}`. Expect `status` equal to `ok` and `mock` equal to `true`. If the client lists tools but cannot reach the mock, check that the HTTP mock is still running. If port 18100 is busy, start the mock with `--port 18101` and set `JEV_BRAIN_URL=http://127.0.0.1:18101` in the stdio process environment. If the client cannot launch the stdio process, check that the configured file exists. Moving or recreating the venv can change that path.

`jev-brain install` also previews the built-in user-level configuration for each client. For a new server it uses the installed executable’s absolute path. Existing server entries and their restrictions are preserved. Review its plan locally. Passing `--yes` writes the proposed config. A CLI-capable agent can use the [bundled skill](../src/jev_brain/skill/SKILL.md) for handoff previews.
