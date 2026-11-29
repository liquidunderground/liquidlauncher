from __future__ import annotations

import copy
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

import toml

from ll_info import http_headers


DEFAULT_CURRENT_PROFILE = "default.toml"
DEFAULT_MASTER_SERVERS = [
    {"servername": "weissblatt.cc Snitch", "url": "https://ms.weissblatt.cc/liquidms/snitch/", "api": "snitch"},
    {"servername": "weissblatt.cc SRB2", "url": "https://ms.weissblatt.cc/api/srb2http", "api": "v1"},
    {"servername": "SRB2 Official", "url": "https://ds.ms.srb2.org/MS/0", "api": "v1"},
    {"servername": "SRB2Classic HTTP", "url": "https://ms.srb2classic.net/MS/0", "api": "v1"},
    {"servername": "SRB2Kart Official", "url": "https://ms.kartkrew.org/ms/api/games/SRB2Kart/10", "api": "kartv2"},
    {"servername": "Ring Racers Official", "url": "https://ms.kartkrew.org/ms/api/games/RingRacers/4", "api": "kartv2"},
]
DEFAULT_GLOBAL_SETTINGS = {
    "current_profile": DEFAULT_CURRENT_PROFILE,
    "current_ms": 0,
    "modsources": ["srb2mb_srb2", "srb2mb_srb2_ports", "srb2mb_srb2kart", "srb2mb_drrr", "netgame"],
    "rss": [
        "https://liquidunderground.github.io/feed.rss",
        "https://srb2.org/feed",
        "https://www.sonicstadium.org/rss/5-all-sonic-news.xml/",
    ],
    "devsettings": {
        "http_user_agent": http_headers["User-Agent"],
        "verbose_serverinfo": False,
        "show_unresponsive_netgames": False,
    },
    "masterservers": DEFAULT_MASTER_SERVERS,
}


class ConfigError(Exception):
    def __init__(self, path: str | Path, operation: str, cause: object | None = None):
        self.path = Path(path)
        self.operation = operation
        self.cause = cause

        message = f"Unable to {operation} {self.path}"
        if cause is not None:
            message = f"{message}: {cause}"
        super().__init__(message)


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = toml.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, toml.TomlDecodeError) as exc:
        raise ConfigError(path, "read", exc) from exc

    if not isinstance(data, dict):
        raise ConfigError(path, "read", "top-level TOML value is not a table")
    return data


def _write_toml(path: Path, data: Mapping[str, Any]) -> None:
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            toml.dump(dict(data), handle)
        os.replace(temporary_path, path)
    except (OSError, TypeError, ValueError) as exc:
        raise ConfigError(path, "write", exc) from exc
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _coerce_paths(paths: ConfigPaths | str | Path | None, base_dir: str | Path | None) -> ConfigPaths:
    if paths is not None and base_dir is not None:
        raise ValueError("Pass either paths or base_dir, not both")

    if isinstance(paths, ConfigPaths):
        return paths
    if paths is not None:
        return ConfigPaths(paths)
    return ConfigPaths.discover(base_dir=base_dir)


class ConfigPaths:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser()

    @property
    def config_file(self) -> Path:
        return self.root / "config.toml"

    @property
    def profiles_dir(self) -> Path:
        return self.root / "profiles"

    @property
    def bookmarks_file(self) -> Path:
        return self.root / "bookmarks.toml"

    @property
    def legacy_master_servers_file(self) -> Path:
        return self.root / "masterservers.toml"

    @classmethod
    def discover(
        cls,
        base_dir: str | Path | None = None,
        *,
        platform: str | None = None,
        env: Mapping[str, str] | None = None,
        cwd: str | Path | None = None,
    ) -> ConfigPaths:
        if base_dir is not None:
            return cls(base_dir)

        platform_name = sys.platform if platform is None else platform
        environment = os.environ if env is None else env
        working_directory = Path.cwd() if cwd is None else Path(cwd)

        candidates: list[Path] = []
        if platform_name == "win32":
            candidates.append(working_directory / ".liquidlauncher")
        elif platform_name.startswith("linux"):
            xdg_config_home = environment.get("XDG_CONFIG_HOME")
            if xdg_config_home:
                xdg_path = Path(xdg_config_home).expanduser()
                if xdg_path.is_absolute():
                    candidates.append(xdg_path / "liquidlauncher")

            home = environment.get("HOME")
            if home:
                home_path = Path(home).expanduser()
                if home_path.is_absolute():
                    candidates.append(home_path / ".liquidlauncher")

            candidates.append(working_directory / ".liquidlauncher")
        else:
            candidates.append(working_directory / ".liquidlauncher")

        unique_candidates = []
        for candidate in candidates:
            if candidate not in unique_candidates:
                unique_candidates.append(candidate)

        for candidate in unique_candidates:
            if (candidate / "config.toml").is_file():
                return cls(candidate)

        return cls(unique_candidates[0])

    def ensure_directories(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            self.profiles_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(self.root, "create", exc) from exc


class GeneralConfig:
    def __init__(
        self,
        paths: ConfigPaths | str | Path | None = None,
        *,
        base_dir: str | Path | None = None,
    ):
        self.paths = _coerce_paths(paths, base_dir)

    def default_settings(self) -> dict[str, Any]:
        return copy.deepcopy(DEFAULT_GLOBAL_SETTINGS)

    def ensure_defaults(self) -> None:
        self.paths.ensure_directories()

        config_exists = self.paths.config_file.is_file()
        raw_settings = _read_toml(self.paths.config_file) if config_exists else {}
        settings = self._merge_settings(raw_settings) if config_exists else self.default_settings()
        changed = False

        if "masterservers" not in raw_settings:
            legacy_master_servers = self._load_legacy_master_servers()
            if legacy_master_servers is not None:
                settings["masterservers"] = legacy_master_servers
                changed = True

        if not config_exists or changed:
            self.save(settings)

        if not self.paths.bookmarks_file.is_file():
            self.save_bookmarks({})

    def load(self) -> dict[str, Any]:
        if not self.paths.config_file.is_file():
            return self.default_settings()
        return self._merge_settings(_read_toml(self.paths.config_file))

    def save(self, settings: Mapping[str, Any]) -> None:
        _write_toml(self.paths.config_file, settings)

    def load_master_servers(self) -> list[dict[str, Any]]:
        servers = self.load().get("masterservers", [])
        if not isinstance(servers, list):
            raise ConfigError(self.paths.config_file, "read", "masterservers must be a list")

        result = []
        for server in servers:
            if not isinstance(server, Mapping):
                raise ConfigError(self.paths.config_file, "read", "master server entry must be a table")
            result.append(dict(server))
        return result

    def save_master_servers(self, servers: list[dict[str, Any]]) -> None:
        settings = self.load()
        settings["masterservers"] = [dict(server) for server in servers]
        self.save(settings)

    def load_bookmarks(self) -> dict[str, Any]:
        if not self.paths.bookmarks_file.is_file():
            return {}
        return _read_toml(self.paths.bookmarks_file)

    def save_bookmarks(self, bookmarks: Mapping[str, Any]) -> None:
        _write_toml(self.paths.bookmarks_file, bookmarks)

    def _merge_settings(self, data: Mapping[str, Any]) -> dict[str, Any]:
        settings = self.default_settings()
        settings.update(data)

        default_devsettings = self.default_settings()["devsettings"]
        loaded_devsettings = data.get("devsettings")
        if isinstance(loaded_devsettings, Mapping):
            settings["devsettings"] = {**default_devsettings, **dict(loaded_devsettings)}
        else:
            settings["devsettings"] = default_devsettings

        loaded_master_servers = data.get("masterservers")
        if "masterservers" not in data or not isinstance(loaded_master_servers, list):
            legacy_master_servers = self._load_legacy_master_servers()
            if legacy_master_servers is not None:
                settings["masterservers"] = legacy_master_servers
            else:
                settings["masterservers"] = copy.deepcopy(DEFAULT_MASTER_SERVERS)

        return settings

    def _load_legacy_master_servers(self) -> list[dict[str, Any]] | None:
        if not self.paths.legacy_master_servers_file.is_file():
            return None

        data = _read_toml(self.paths.legacy_master_servers_file)
        servers = data.get("masterservers")
        if not isinstance(servers, list):
            return None

        result = []
        for server in servers:
            if not isinstance(server, Mapping):
                return None
            result.append(dict(server))
        return result


class ProfileConfig:
    def __init__(
        self,
        paths: ConfigPaths | str | Path | None = None,
        *,
        base_dir: str | Path | None = None,
    ):
        self.paths = _coerce_paths(paths, base_dir)

    def path_for(self, name: str) -> Path:
        if not name or Path(name).name != name:
            raise ValueError(f"Invalid profile name: {name!r}")
        return self.paths.profiles_dir / name

    def exists(self, name: str) -> bool:
        return self.path_for(name).is_file()

    def list_profiles(self) -> list[str]:
        self.paths.ensure_directories()
        return sorted(path.name for path in self.paths.profiles_dir.glob("*.toml") if path.is_file())

    def load(self, name: str) -> dict[str, Any] | None:
        path = self.path_for(name)
        if not path.is_file():
            return None
        return _read_toml(path)

    def save(self, name: str, settings: Mapping[str, Any]) -> None:
        self.paths.ensure_directories()
        _write_toml(self.path_for(name), settings)

    def delete(self, name: str) -> None:
        self.path_for(name).unlink(missing_ok=True)
