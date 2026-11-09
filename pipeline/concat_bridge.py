"""Concat Native Video Editor Integration for Shorts Studio Pro.
Communicates directly with Concat's built-in MCP (Model Context Protocol) engine
for local GPU-accelerated video editing, timeline assembly, and 4K exports.
"""
import os
import json
import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

CONCAT_EXE = Path(r"C:\Users\ijayd\AppData\Local\Programs\Concat\concat.exe")

def is_available() -> bool:
    """Checks if Concat is installed on the local machine."""
    return CONCAT_EXE.exists()

class ConcatMCPClient:
    """Lightweight JSON-RPC client communicating with Concat over stdio."""
    def __init__(self, exe_path: Path = None):
        self.exe = str(exe_path or CONCAT_EXE)
        self.proc = None
        self._msg_id = 0

    def start(self):
        if not Path(self.exe).exists():
            raise FileNotFoundError(f"Concat binary not found at {self.exe}")
        self.proc = subprocess.Popen(
            [self.exe, "--mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1
        )
        # Initialize handshake
        self._call_raw("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "ShortsStudioPro", "version": "2.0"}
        })

    def _call_raw(self, method: str, params: dict) -> dict:
        self._msg_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._msg_id,
            "method": method,
            "params": params
        }
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            return {}
        return json.loads(line)

    def call_tool(self, tool_name: str, arguments: dict = None) -> dict:
        """Invokes a Concat MCP tool."""
        res = self._call_raw("tools/call", {
            "name": tool_name,
            "arguments": arguments or {}
        })
        if res.get("error"):
            logger.error(f"Concat MCP error ({tool_name}): {res['error']}")
            return {"error": res["error"]}
        
        result = res.get("result", {})
        structured = result.get("structuredContent")
        if structured:
            return structured
        
        content = result.get("content", [])
        if content and content[0].get("text"):
            try:
                return json.loads(content[0]["text"])
            except Exception:
                return {"text": content[0]["text"]}
        return result

    def close(self):
        if self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def create_shorts_project(project_dir: Path, name: str = "Shorts_Project",
                          width: int = 1080, height: int = 1920, fps: int = 30) -> bool:
    """
    Initializes a new native Concat project folder formatted for 9:16 vertical Shorts.
    You can open this project folder in the Concat desktop app to view the visual timeline.
    """
    if not is_available():
        logger.warning("Concat executable is not installed on this machine.")
        return False

    project_dir.mkdir(parents=True, exist_ok=True)
    try:
        with ConcatMCPClient() as client:
            res = client.call_tool("project_create", {
                "path": str(project_dir),
                "name": name,
                "width": width,
                "height": height,
                "fps": fps
            })
            logger.info(f"🎬 Created native Concat project at {project_dir}")
            return True
    except Exception as e:
        logger.error(f"Failed to create Concat project: {e}")
        return False

