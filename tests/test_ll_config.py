import pytest

from ll_config import ConfigError, ConfigPaths, GeneralConfig, ProfileConfig


def test_explicit_base_dir_wins(tmp_path):
    paths = ConfigPaths.discover(
        base_dir=tmp_path,
        platform="win32",
        env={"XDG_CONFIG_HOME": "/tmp/xdg", "HOME": "/tmp/home"},
        cwd=tmp_path / "cwd",
    )

    assert paths.root == tmp_path


def test_windows_uses_working_directory(tmp_path):
    paths = ConfigPaths.discover(platform="win32", env={}, cwd=tmp_path)

    assert paths.root == tmp_path / ".liquidlauncher"


def test_linux_uses_xdg_config_home(tmp_path):
    xdg = tmp_path / "xdg"
    paths = ConfigPaths.discover(
        platform="linux",
        env={"XDG_CONFIG_HOME": str(xdg), "HOME": str(tmp_path / "home")},
        cwd=tmp_path / "cwd",
    )

    assert paths.root == xdg / "liquidlauncher"


def test_linux_uses_home_when_xdg_is_unset(tmp_path):
    home = tmp_path / "home"
    paths = ConfigPaths.discover(
        platform="linux",
        env={"HOME": str(home)},
        cwd=tmp_path / "cwd",
    )

    assert paths.root == home / ".liquidlauncher"


def test_linux_uses_working_directory_as_final_fallback(tmp_path):
    paths = ConfigPaths.discover(platform="linux", env={}, cwd=tmp_path)

    assert paths.root == tmp_path / ".liquidlauncher"


def test_relative_xdg_config_home_is_ignored(tmp_path):
    home = tmp_path / "home"
    paths = ConfigPaths.discover(
        platform="linux",
        env={"XDG_CONFIG_HOME": "relative", "HOME": str(home)},
        cwd=tmp_path / "cwd",
    )

    assert paths.root == home / ".liquidlauncher"


def test_existing_config_wins_over_empty_preferred_directory(tmp_path):
    cwd = tmp_path / "cwd"
    legacy_root = cwd / ".liquidlauncher"
    legacy_root.mkdir(parents=True)
    (legacy_root / "config.toml").write_text("current_profile = \"default.toml\"\n", encoding="utf-8")

    paths = ConfigPaths.discover(
        platform="linux",
        env={"XDG_CONFIG_HOME": str(tmp_path / "xdg"), "HOME": str(tmp_path / "home")},
        cwd=cwd,
    )

    assert paths.root == legacy_root


def test_existing_xdg_config_wins_over_legacy_config(tmp_path):
    xdg_root = tmp_path / "xdg" / "liquidlauncher"
    xdg_root.mkdir(parents=True)
    (xdg_root / "config.toml").write_text("current_profile = \"default.toml\"\n", encoding="utf-8")
    legacy_root = tmp_path / "cwd" / ".liquidlauncher"
    legacy_root.mkdir(parents=True)
    (legacy_root / "config.toml").write_text("current_profile = \"default.toml\"\n", encoding="utf-8")

    paths = ConfigPaths.discover(
        platform="linux",
        env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
        cwd=tmp_path / "cwd",
    )

    assert paths.root == xdg_root


def test_general_config_creates_defaults(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)

    config.ensure_defaults()

    assert (tmp_path / "config.toml").is_file()
    assert (tmp_path / "bookmarks.toml").is_file()
    assert config.load()["masterservers"]
    assert config.load()["devsettings"]["show_unresponsive_netgames"] is False


def test_general_config_round_trip(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)
    settings = config.load()
    settings["current_profile"] = "custom.toml"
    settings["rss"] = ["https://example.com/feed.rss"]
    settings["devsettings"]["verbose_serverinfo"] = True
    settings["devsettings"]["show_unresponsive_netgames"] = True

    config.save(settings)

    loaded = config.load()
    assert loaded["current_profile"] == "custom.toml"
    assert loaded["rss"] == ["https://example.com/feed.rss"]
    assert loaded["devsettings"]["verbose_serverinfo"] is True
    assert loaded["devsettings"]["show_unresponsive_netgames"] is True


def test_general_config_fills_missing_keys(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "config.toml").write_text("current_profile = \"custom.toml\"\n", encoding="utf-8")

    loaded = config.load()

    assert loaded["current_profile"] == "custom.toml"
    assert loaded["devsettings"]["http_user_agent"]
    assert loaded["devsettings"]["show_unresponsive_netgames"] is False
    assert loaded["masterservers"]


def test_master_server_round_trip_stays_in_general_config(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)
    servers = [
        {"servername": "Local", "url": "http://127.0.0.1/snitch", "api": "snitch"},
        {"servername": "Official", "url": "https://ds.ms.srb2.org/MS/0", "api": "v1"},
    ]

    config.save_master_servers(servers)

    assert config.load_master_servers() == servers
    assert config.load()["masterservers"] == servers
    assert not (tmp_path / "masterservers.toml").exists()


def test_legacy_master_server_file_migrates_on_default_creation(tmp_path):
    legacy_servers = [{"servername": "Legacy", "url": "http://127.0.0.1/snitch", "api": "snitch"}]
    (tmp_path / "masterservers.toml").write_text(
        '[[masterservers]]\nservername = "Legacy"\nurl = "http://127.0.0.1/snitch"\napi = "snitch"\n',
        encoding="utf-8",
    )
    config = GeneralConfig(base_dir=tmp_path)

    config.ensure_defaults()

    assert config.load_master_servers() == legacy_servers


def test_bookmark_round_trip(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)
    bookmarks = {
        "127.0.0.1": {
            "ip": "127.0.0.1",
            "port": "5029",
            "game": "SRB2",
            "version": "2.2.15",
        }
    }

    config.save_bookmarks(bookmarks)

    assert config.load_bookmarks() == bookmarks


def test_profile_round_trip_and_listing(tmp_path):
    profiles = ProfileConfig(base_dir=tmp_path)
    profile = {"player": {"name": "Sonic"}}

    profiles.save("default.toml", profile)
    profiles.save("second.toml", profile)

    assert profiles.exists("default.toml")
    assert profiles.load("default.toml") == profile
    assert profiles.list_profiles() == ["default.toml", "second.toml"]

    profiles.delete("second.toml")

    assert not profiles.exists("second.toml")
    assert profiles.list_profiles() == ["default.toml"]


def test_missing_profile_returns_none(tmp_path):
    profiles = ProfileConfig(base_dir=tmp_path)

    assert profiles.load("missing.toml") is None


def test_profile_names_cannot_escape_profile_directory(tmp_path):
    profiles = ProfileConfig(base_dir=tmp_path)

    with pytest.raises(ValueError):
        profiles.load("../config.toml")


def test_malformed_config_raises_config_error(tmp_path):
    config = GeneralConfig(base_dir=tmp_path)
    (tmp_path / "config.toml").write_text("not = [valid", encoding="utf-8")

    with pytest.raises(ConfigError):
        config.load()


def test_paths_are_shared_between_config_classes(tmp_path):
    paths = ConfigPaths(tmp_path / "state")
    general = GeneralConfig(paths)
    profiles = ProfileConfig(paths)

    assert general.paths is profiles.paths
    assert general.paths.root == tmp_path / "state"
