"""Local admin channel used by Bellwright's dedicated server."""

import json
import secrets
import socket
import time


def new_channel():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return {"port": listener.getsockname()[1], "secret": secrets.token_hex(32)}


def command(channel, name, args=None):
    with socket.create_connection(("127.0.0.1", channel["port"]), timeout=3) as connection:
        with connection.makefile("rb") as stream:
            deadline = time.monotonic() + 45

            def receive():
                connection.settimeout(max(0.001, deadline - time.monotonic()))
                line = stream.readline(65537)
                if not line.endswith(b"\n") or len(line) > 65536:
                    raise ValueError("Invalid Bellwright admin response")
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError("Invalid Bellwright admin response")
                return message

            connection.sendall(json.dumps({"secret": channel["secret"]}).encode() + b"\n")
            hello = receive()
            if hello.get("hello") is not True or hello.get("protocol") != 1:
                raise ValueError("Unsupported Bellwright admin protocol")
            request = {"id": 1, "cmd": name, "args": args or {}}
            connection.sendall(json.dumps(request).encode() + b"\n")
            while time.monotonic() < deadline:
                reply = receive()
                if reply.get("id") == 1:
                    result = reply.get("result")
                    return result if reply.get("ok") is True and isinstance(result, dict) else None
            raise TimeoutError("Bellwright admin command timed out")


def save_world(channel):
    result = command(channel, "saveworld")
    return result is not None and result.get("saved") is True


def validate_world_settings(settings, changes):
    if not isinstance(changes, dict):
        raise ValueError("World settings must be an object.")
    available = {setting["name"]: setting for setting in settings}
    validated = {}
    for name, value in changes.items():
        setting = available.get(name)
        if setting is None:
            raise ValueError(f"Unknown world setting: {name}")
        kind = setting["kind"]
        valid = (kind == "bool" and isinstance(value, bool)
                 or kind == "enum" and isinstance(value, str) and value in setting["options"]
                 or kind == "number" and type(value) in (int, float)
                 and setting["min"] <= value <= setting["max"])
        if not valid:
            raise ValueError(f"Invalid value for {setting['label']}.")
        validated[name] = value
    return validated
