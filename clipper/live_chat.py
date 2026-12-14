"""Anonymous Twitch IRC reader for unique-chatters-per-window live signals."""
import re
import socket
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import urlparse


_CHANNEL = re.compile(r"^[A-Za-z0-9_]{1,25}$")
_BOT_NAMES = {"nightbot", "streamelements", "moobot", "sery_bot", "fossabot"}


def twitch_channel(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.hostname not in {"twitch.tv", "www.twitch.tv", "m.twitch.tv"}:
        return None
    channel = parsed.path.strip("/").split("/", 1)[0]
    return channel.lower() if _CHANNEL.fullmatch(channel) else None


class TwitchChatMonitor:
    def __init__(self, url: str, log_path: Path, window_seconds: int = 10):
        self.channel = twitch_channel(url)
        self.log_path = log_path
        self.window_seconds = window_seconds
        self.started_at = time.monotonic()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._users: dict[int, set[str]] = {}
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    @property
    def supported(self) -> bool:
        return self.channel is not None

    def start(self) -> None:
        if not self.supported:
            return
        self._thread = threading.Thread(target=self._read, name="clipit-twitch-chat", daemon=True)
        self._thread.start()

    def add_message(self, username: str, at: float | None = None) -> None:
        name = username.casefold().strip()
        if not name or name in _BOT_NAMES:
            return
        elapsed = max(0.0, (at if at is not None else time.monotonic()) - self.started_at)
        bucket = int(elapsed // self.window_seconds) * self.window_seconds
        with self._lock:
            self._users.setdefault(bucket, set()).add(name)

    def activity(self) -> dict[int, int]:
        with self._lock:
            return {bucket: len(users) for bucket, users in self._users.items()}

    def stop(self) -> dict[int, int]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        return self.activity()

    def _read(self) -> None:
        try:
            raw = socket.create_connection(("irc.chat.twitch.tv", 6697), timeout=10)
            connection = ssl.create_default_context().wrap_socket(raw, server_hostname="irc.chat.twitch.tv")
            connection.settimeout(1)
            connection.sendall(
                b"PASS SCHMOOPIIE\r\n"
                + f"NICK justinfan{int(time.time()) % 1000000}\r\n".encode("ascii")
                + b"CAP REQ :twitch.tv/tags twitch.tv/commands\r\n"
                + f"JOIN #{self.channel}\r\n".encode("ascii")
            )
            buffer = ""
            while not self._stop.is_set():
                try:
                    chunk = connection.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    raise ConnectionError("Twitch chat closed the connection")
                buffer += chunk.decode("utf-8", errors="replace")
                parts = buffer.split("\r\n")
                lines, buffer = parts[:-1], parts[-1]
                for line in lines:
                    if line.startswith("PING "):
                        connection.sendall(f"PONG {line[5:]}\r\n".encode("ascii"))
                    elif " PRIVMSG " in line:
                        prefix = line.split(" ", 1)[0].lstrip(":")
                        username = prefix.split("!", 1)[0].split("@", 1)[0]
                        self.add_message(username)
            connection.close()
        except (OSError, ssl.SSLError, ConnectionError) as error:
            self.error = str(error)[:300]
            self.log_path.write_text(f"Twitch chat signals unavailable: {self.error}\n", encoding="utf-8")
