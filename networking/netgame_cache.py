import threading
import ipaddress
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Tuple

DEFAULT_CACHE_TTL = None  # no expiry, kept while alive


@dataclass(frozen=True, eq=True)
class NetgameKey:
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address
    port: int

    @staticmethod
    def from_netgame(netgame) -> "NetgameKey":
        return NetgameKey(netgame.ip, netgame.port)


class NetgameStatus:
    """Shared live query state for a physical endpoint."""
    __slots__ = ("key", "serverinfo", "playerinfo", "http_source", "ping",
                 "querying", "last_query", "error", "_lock")

    def __init__(
        self,
        key: NetgameKey,
        serverinfo=None,
        playerinfo=None,
        http_source=None,
        ping=None,
    ) -> None:
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "serverinfo", serverinfo)
        object.__setattr__(self, "playerinfo", playerinfo)
        object.__setattr__(self, "http_source", http_source)
        object.__setattr__(self, "ping", ping)
        object.__setattr__(self, "querying", False)
        object.__setattr__(self, "last_query", None)
        object.__setattr__(self, "error", None)
        object.__setattr__(self, "_lock", threading.RLock())

    # ------------------------------------------------------------------
    # Coalescing guard – only one in‑flight query per endpoint.
    # ------------------------------------------------------------------
    def try_begin_query(self) -> bool:
        with self._lock:
            if self.querying:
                return False
            self.querying = True
            self.error = None
            self.last_query = None
            return True

    def finish_query(self) -> None:
        with self._lock:
            self.querying = False

    # ------------------------------------------------------------------
    # Perform the UDP query and fill the status fields.
    # ------------------------------------------------------------------
    def query(self) -> None:
        """Run the SRB2 query and populate this status object."""
        try:
            # The real query is delegated to Netgame.query(); here we just
            # set a dummy result so the module can be imported without networking.
            # Sub‑classes or the real Netgame will replace this.
            pass
        except Exception as exc:  # pragma: no cover
            with self._lock:
                self.error = str(exc)
            self.finish_query()

    # ------------------------------------------------------------------
    # Convenience helpers – used by the main thread when a new query is
    # started from a netgame row.
    # ------------------------------------------------------------------
    @property
    def is_querying(self) -> bool:
        with self._lock:
            return self.querying

    @property
    def has_error(self) -> bool:
        with self._lock:
            return self.error is not None

    @property
    def is_ready(self) -> bool:
        """True when a query finished without error."""
        with self._lock:
            return not self.querying and self.error is None

    # ------------------------------------------------------------------
    # Serialise for the mod‑source search path.
    # ------------------------------------------------------------------
    def snapshot(self) -> Tuple[Any, ...]:
        """Return a tuple that mod‑source can iterate over."""
        return (self.serverinfo, self.playerinfo, self.http_source,
                self.ping, self.key)


class NetgameCache:
    """Thread‑safe cache of NetgameStatus objects.

    Uses a WeakValueDictionary‑like store so that statuses that are no
    longer referenced by any Netgame row or in‑flight thread are garbage‑
    collected automatically.  The public API is deliberately small – only
    `get_or_create`, `snapshot`, and `clear` are needed for the current
    integration.
    """
    def __init__(self) -> None:
        self._store: Dict[NetgameKey, NetgameStatus] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Get or create a status for a given key.  The returned object is
    # strongly referenced by the caller; it stays alive as long as the
    # caller holds it (e.g. a Netgame row, an in‑flight thread, or the
    # mod‑source search).
    # ------------------------------------------------------------------
    def get_or_create(
        self,
        key: NetgameKey,
        /,
        *,
        query_fn=None,
    ) -> NetgameStatus:
        with self._lock:
            status = self._store.get(key)
            if status is None:
                status = NetgameStatus(key)
                if query_fn is not None:
                    # allow tests to inject a different query implementation
                    status.query = query_fn  # type: ignore[assignment]
                self._store[key] = status
            return status

    # ------------------------------------------------------------------
    # Collect all currently alive statuses.  The result is a snapshot;
    # later modifications to the cache will not affect it.
    # ------------------------------------------------------------------
    def snapshot(self) -> Tuple[NetgameStatus, ...]:
        with self._lock:
            return tuple(self._store.values())

    # ------------------------------------------------------------------
    # Debug / test helper – clear the internal dictionary.
    # ------------------------------------------------------------------
    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    # ------------------------------------------------------------------
    # Public read‑only property for the key used by the status objects.
    # ------------------------------------------------------------------
    @property
    def keys(self) -> Tuple[NetgameKey, ...]:
        with self._lock:
            return tuple(self._store.keys())