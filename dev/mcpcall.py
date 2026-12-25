"""Talks to a running `defcon-mcp --http` server exactly as an MCP client does, one call per invocation.

    python dev/mcpcall.py instructions
    python dev/mcpcall.py tools [--full]
    python dev/mcpcall.py call TOOL ['{"json": "arguments"}']
    python dev/mcpcall.py resource defcon://rules
    python dev/mcpcall.py prompt play_match ['{"territory": "europe"}']

DEFCON_MCP_URL    the server (default http://127.0.0.1:8765/mcp)
DEFCON_MCP_LOG    a JSONL file that gets one line per call: tool, arguments, characters and pictures returned, real seconds
DEFCON_MCP_PICS   folder for pictures that tools return (default: ./pictures); their paths are printed

The server keeps one seat for everybody who connects, so separate invocations continue the same match.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path

from mcp import Client

URL = os.environ.get("DEFCON_MCP_URL", "http://127.0.0.1:8765/mcp")


def _log(entry: dict) -> None:
    path = os.environ.get("DEFCON_MCP_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")


async def main(words: list[str]) -> int:
    if not words:
        print(__doc__)
        return 2
    command, rest = words[0], words[1:]
    async with Client(URL, read_timeout_seconds=120) as client:
        if command == "instructions":
            print(client.instructions or "")
        elif command == "tools":
            for tool in (await client.list_tools()).tools:
                print(f"## {tool.name}\n{tool.description}\n")
                if "--full" in rest:
                    print(json.dumps(tool.input_schema, indent=1), "\n")
                else:
                    for name, schema in (tool.input_schema.get("properties") or {}).items():
                        required = "" if name in (tool.input_schema.get("required") or []) else "?"
                        kind = schema.get("type", "") + (f" {schema['enum']}" if "enum" in schema else "") + (f" of {schema['items'].get('enum') or schema['items'].get('type')}" if "items" in schema else "")
                        print(f"  {name}{required} ({kind}): {schema.get('description', '')}")
                    print()
        elif command == "call":
            name = rest[0]
            arguments = json.loads(rest[1]) if len(rest) > 1 else {}
            began = time.monotonic()
            result = await client.call_tool(name, arguments)
            took = time.monotonic() - began
            characters, pictures = 0, []
            for part in result.content:
                if getattr(part, "type", "") == "text":
                    characters += len(part.text)
                    print(part.text)
                elif getattr(part, "type", "") == "image":
                    folder = Path(os.environ.get("DEFCON_MCP_PICS", "pictures"))
                    folder.mkdir(parents=True, exist_ok=True)
                    file = folder / f"{time.strftime('%H%M%S')}-{name}-{len(list(folder.iterdir()))}.{part.mime_type.split('/')[-1]}"
                    file.write_bytes(base64.b64decode(part.data))
                    pictures.append(str(file.resolve()))
                    print(f"[picture saved: {file.resolve()}]")
            if result.is_error:
                print("[the tool reported an error]")
            _log({"at": time.time(), "tool": name, "arguments": arguments, "characters": characters, "pictures": len(pictures), "seconds": round(took, 2),
                  "error": bool(result.is_error)})
            return 1 if result.is_error else 0
        elif command == "resource":
            for part in (await client.read_resource(rest[0])).contents:
                print(getattr(part, "text", ""))
        elif command == "prompt":
            arguments = json.loads(rest[1]) if len(rest) > 1 else {}
            for message in (await client.get_prompt(rest[0], arguments)).messages:
                print(getattr(message.content, "text", ""))
        else:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
