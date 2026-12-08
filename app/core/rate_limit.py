"""Basic WebSocket rate limiting and per-IP connection tracking."""

from __future__ import annotations

import time
from collections import defaultdict, deque


class WebSocketRateLimiter:
    """In-memory rate limiter for WebSocket connections and message frequency."""

    def __init__(self, max_connections_per_ip: int, max_messages_per_minute: int) -> None:
        self.max_connections_per_ip = max_connections_per_ip
        self.max_messages_per_minute = max_messages_per_minute
        self._active_connections: dict[str, int] = defaultdict(int)
        self._message_timestamps: dict[str, deque[float]] = defaultdict(deque)

    def acquire_connection(self, client_ip: str) -> bool:
        """Reserve a WebSocket slot for an IP if below the concurrent limit."""
        if self._active_connections[client_ip] >= self.max_connections_per_ip:
            return False
        self._active_connections[client_ip] += 1
        return True

    def release_connection(self, client_ip: str) -> None:
        """Release a WebSocket slot when a client disconnects."""
        current = self._active_connections.get(client_ip, 0)
        if current <= 1:
            self._active_connections.pop(client_ip, None)
        else:
            self._active_connections[client_ip] = current - 1

    def allow_message(self, connection_key: str) -> bool:
        """Check whether a connection is within its 60-second message budget."""
        now = time.monotonic()
        window = self._message_timestamps[connection_key]
        cutoff = now - 60.0
        while window and window[0] < cutoff:
            window.popleft()
        if len(window) >= self.max_messages_per_minute:
            return False
        window.append(now)
        return True

    def clear_connection(self, connection_key: str) -> None:
        """Remove per-connection message tracking state."""
        self._message_timestamps.pop(connection_key, None)
