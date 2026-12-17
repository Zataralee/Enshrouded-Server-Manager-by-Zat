"""Local admin channel used by Bellwright's dedicated server."""

import json
import secrets
import socket
import time


def new_channel():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return {"port": listener.getsockname()[1], "secret": secrets.token_hex(32)}


def save_world(channel):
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
            connection.sendall(b'{"id":1,"cmd":"saveworld","args":{}}\n')
            while time.monotonic() < deadline:
                reply = receive()
                if reply.get("id") == 1:
                    result = reply.get("result")
                    return reply.get("ok") is True and isinstance(result, dict) and result.get("saved") is True
            raise TimeoutError("Bellwright save confirmation timed out")
