"""Shared SSH utilities — unified client management, password and key auth."""
import os

import paramiko

_SSH_CLIENTS: dict[str, paramiko.SSHClient] = {}


def get_ssh_client(host: str, username: str, *,
                   password: str | None = None,
                   key_path: str | None = None,
                   timeout: int = 10) -> paramiko.SSHClient | None:
    """Return a cached SSH client. Uses key-based auth if key_path
    is given, otherwise falls back to password auth."""

    if key_path:
        cache_key = f"{username}@{host}:key={os.path.expanduser(key_path)}"
    else:
        cache_key = f"{username}@{host}"

    if cache_key in _SSH_CLIENTS:
        try:
            transport = _SSH_CLIENTS[cache_key].get_transport()
            if transport and transport.is_active():
                return _SSH_CLIENTS[cache_key]
        except Exception:
            pass
        del _SSH_CLIENTS[cache_key]

    if not password and not key_path:
        return None

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        if key_path:
            expanded = os.path.expanduser(key_path)
            client.connect(host, username=username,
                           key_filename=expanded, timeout=timeout)
        else:
            client.connect(host, username=username,
                           password=password, timeout=timeout)
        _SSH_CLIENTS[cache_key] = client
        return client
    except Exception:
        try:
            client.close()
        except Exception:
            pass
        return None
