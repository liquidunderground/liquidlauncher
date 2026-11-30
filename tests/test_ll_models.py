import os
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import Qt

import networking.ms_query as ms_query
import networking.srb2query as srb2query
from ll_config import GeneralConfig
from ll_models import (
    DEFAULT_MASTER_SERVER,
    MASTER_SERVER_ROWS_MIME,
    MASTER_SERVER_TYPES,
    MasterServerAPIDelegate,
    MasterServerTableModel,
    NetgameTableModel,
    make_master_server,
    unique_netgames,
)
from networking.ms_query import Netgame
from networking.netgame_cache import NetgameCache, NetgameStatus


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    yield app


def test_insert_rows_uses_snitch_default(qapp):
    model = MasterServerTableModel()

    assert model.insertRows(0, 2)
    assert model.rowCount() == 2
    assert len(model.netgame_table_models) == 2
    assert isinstance(model.getMasterserverByRow(0), ms_query.SnitchV1MasterServer)
    assert model.data(model.index(0, 0)) == DEFAULT_MASTER_SERVER["servername"]
    assert model.data(model.index(0, 1)) == DEFAULT_MASTER_SERVER["url"]
    assert model.data(model.index(0, 2)) == DEFAULT_MASTER_SERVER["api"]
    assert model.flags(model.index(0, 0)) & Qt.ItemFlag.ItemIsEditable
    assert model.export()[0] == DEFAULT_MASTER_SERVER


@pytest.mark.parametrize("api", sorted(MASTER_SERVER_TYPES))
def test_append_creates_correct_type(qapp, api):
    model = MasterServerTableModel()

    model.appendMasterserver(
        {
            "servername": api,
            "url": f"https://example.test/{api}",
            "api": api,
        }
    )

    assert isinstance(model.getMasterserverByRow(0), MASTER_SERVER_TYPES[api])
    assert len(model.netgame_table_models) == 1


def test_set_data_edits_fields_and_api_type(qapp):
    model = MasterServerTableModel()
    model.appendMasterserver(dict(DEFAULT_MASTER_SERVER))
    row = 0

    assert model.setData(model.index(row, 0), "edited")
    assert model.setData(model.index(row, 1), "https://edited.test/")
    assert model.setData(model.index(row, 2), "v1")

    server = model.getMasterserverByRow(row)
    assert server.servername == "edited"
    assert server.url == "https://edited.test/"
    assert server.api == "v1"
    assert isinstance(server, ms_query.SRB2HTTPMasterServer)
    assert model.export()[row] == {
        "servername": "edited",
        "url": "https://edited.test/",
        "api": "v1",
    }


def test_unknown_api_does_not_mutate_row(qapp):
    model = MasterServerTableModel()
    model.appendMasterserver(dict(DEFAULT_MASTER_SERVER))

    assert not model.setData(model.index(0, 2), "bogus")
    assert model.getMasterserverByRow(0).api == "snitch"
    assert isinstance(model.getMasterserverByRow(0), ms_query.SnitchV1MasterServer)
    assert len(model.master_servers) == len(model.netgame_table_models) == 1

    with pytest.raises(ValueError):
        make_master_server({"servername": "bad", "url": "https://bad.test/", "api": "bogus"})


def test_api_delegate_round_trips(qapp):
    model = MasterServerTableModel()
    model.appendMasterserver(dict(DEFAULT_MASTER_SERVER))
    delegate = MasterServerAPIDelegate()
    index = model.index(0, 2)

    editor = delegate.createEditor(None, None, index)
    delegate.setEditorData(editor, index)
    assert editor.currentData() == "snitch"

    editor.setCurrentIndex(editor.findData("kartv2"))
    delegate.setModelData(editor, model, index)

    assert model.getMasterserverByRow(0).api == "kartv2"
    assert isinstance(model.getMasterserverByRow(0), ms_query.SRB2KartMasterServer)


def test_export_round_trips_through_config(qapp, tmp_path):
    model = MasterServerTableModel()
    for api in sorted(MASTER_SERVER_TYPES):
        model.appendMasterserver(
            {
                "servername": api,
                "url": f"https://example.test/{api}",
                "api": api,
            }
        )

    exported = model.export()
    config = GeneralConfig(base_dir=tmp_path)
    config.save_master_servers(exported)

    assert config.load_master_servers() == exported


def _make_numbered_model(count):
    model = MasterServerTableModel()
    for row in range(count):
        model.appendMasterserver(
            {
                "servername": f"S{row}",
                "url": f"https://example.test/{row}",
                "api": "snitch",
            }
        )
    return model


def _apply_qt_noncontiguous_drop(model, selected_rows, destination):
    selected_servers = [model.master_servers[row] for row in sorted(selected_rows)]

    drop_row = destination
    for server in selected_servers:
        source_row = model.master_servers.index(server)
        if drop_row != source_row and drop_row != source_row + 1:
            assert model.moveRow(
                QtCore.QModelIndex(),
                source_row,
                QtCore.QModelIndex(),
                drop_row,
            )
        drop_row = model.master_servers.index(server) + 1


def test_master_server_drag_drop_flags_and_mime(qapp):
    model = _make_numbered_model(1)

    assert model.flags(QtCore.QModelIndex()) & Qt.ItemFlag.ItemIsDropEnabled

    for column in range(3):
        flags = model.flags(model.index(0, column))
        assert flags & Qt.ItemFlag.ItemIsEditable
        assert flags & Qt.ItemFlag.ItemIsDragEnabled
        assert not flags & Qt.ItemFlag.ItemIsDropEnabled

    assert model.supportedDragActions() == Qt.DropAction.MoveAction
    assert model.supportedDropActions() == Qt.DropAction.MoveAction
    assert model.mimeTypes() == [MASTER_SERVER_ROWS_MIME]

    mime_data = model.mimeData([model.index(0, 0)])
    assert isinstance(mime_data, QtCore.QMimeData)
    assert mime_data.hasFormat(MASTER_SERVER_ROWS_MIME)


def test_move_rows_preserves_server_and_netgame_model_identity(qapp):
    model = _make_numbered_model(4)
    servers = list(model.master_servers)
    netgame_models = list(model.netgame_table_models)

    assert model.moveRows(
        QtCore.QModelIndex(),
        0,
        2,
        QtCore.QModelIndex(),
        4,
    )

    assert model.master_servers == [servers[2], servers[3], servers[0], servers[1]]
    assert model.netgame_table_models == [
        netgame_models[2],
        netgame_models[3],
        netgame_models[0],
        netgame_models[1],
    ]
    for new_row, original_row in enumerate((2, 3, 0, 1)):
        assert model.master_servers[new_row] is servers[original_row]
        assert model.netgame_table_models[new_row] is netgame_models[original_row]


def test_move_rows_rejects_noop_and_invalid_moves(qapp):
    model = _make_numbered_model(3)
    servers = list(model.master_servers)
    root = QtCore.QModelIndex()

    assert not model.moveRows(root, 0, 1, root, 0)
    assert not model.moveRows(root, 0, 1, root, 1)
    assert not model.moveRows(root, 0, 0, root, 2)
    assert not model.moveRows(root, -1, 1, root, 2)
    assert not model.moveRows(root, 2, 2, root, 0)
    assert not model.moveRows(root, 0, 1, root, 4)
    assert not model.moveRows(model.index(0, 0), 0, 1, root, 2)
    assert not model.moveRows(root, 0, 1, model.index(0, 0), 2)

    assert model.master_servers == servers


@pytest.mark.parametrize(
    "selected_rows,destination,expected_order",
    [
        ([1, 3, 4], 7, [0, 2, 5, 6, 1, 3, 4]),
        ([0, 3, 5], 2, [1, 0, 3, 5, 2, 4, 6]),
        ([1, 2, 4], 3, [0, 1, 2, 4, 3, 5, 6]),
        ([1, 4], 2, [0, 1, 4, 2, 3, 5, 6]),
    ],
)
def test_noncontiguous_selection_collapses_into_block(
    qapp,
    selected_rows,
    destination,
    expected_order,
):
    model = _make_numbered_model(7)
    servers = list(model.master_servers)
    netgame_models = list(model.netgame_table_models)

    _apply_qt_noncontiguous_drop(model, selected_rows, destination)

    assert [int(server.servername[1:]) for server in model.master_servers] == expected_order
    for new_row, original_row in enumerate(expected_order):
        assert model.master_servers[new_row] is servers[original_row]
        assert model.netgame_table_models[new_row] is netgame_models[original_row]

    selected_positions = sorted(expected_order.index(row) for row in selected_rows)
    assert selected_positions == list(
        range(selected_positions[0], selected_positions[0] + len(selected_positions))
    )


class _DummyThreadPool:
    def __init__(self):
        self.started = []

    def start(self, runnable):
        self.started.append(runnable)


def _make_netgame(ip="127.0.0.1", port=5029, responsive=False, **kwargs):
    netgame = Netgame(ip=ip, port=port, **kwargs)
    if responsive:
        netgame.serverinfo = types.SimpleNamespace()
    return netgame


def _bare_main_window(model, cache=None, pool=None, bookmark_model=None):
    from ll_main import MainWindow

    window = MainWindow.__new__(MainWindow)
    window.current_netgame_table_model = model
    window.netgame_bookmark_model = bookmark_model or NetgameTableModel()
    window.ms_model = type("ModelStub", (), {"netgame_table_models": []})()
    window.netgame_cache = cache or NetgameCache()
    window.thread_pool = pool or _DummyThreadPool()
    return window


def test_begin_query_advances_generation_and_clears(qapp):
    model = NetgameTableModel()
    model.appendNetgame(_make_netgame(responsive=True))

    first = model.begin_query()
    assert first == 1
    assert model.rowCount() == 0
    assert model.is_current_generation(first)

    second = model.begin_query()
    assert second == 2
    assert model.is_current_generation(second)
    assert not model.is_current_generation(first)


def test_begin_query_marks_model_initialized(qapp):
    model = NetgameTableModel()
    assert not model.initialized

    model.begin_query()
    assert model.initialized

    # A failed/empty query result must not make the model query again.
    model.replaceNetgames([])
    assert model.initialized


def test_add_live_netgame_requires_serverinfo(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    assert not model.add_live_netgame(_make_netgame(responsive=False), generation)
    assert model.rowCount() == 0

    assert model.add_live_netgame(_make_netgame(responsive=True), generation)
    assert model.rowCount() == 1


def test_add_live_netgame_rejects_duplicate_keys(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    assert model.add_live_netgame(_make_netgame("127.0.0.1", 5029, True), generation)
    assert not model.add_live_netgame(_make_netgame("127.0.0.1", 5029, True), generation)
    assert model.rowCount() == 1


def test_add_live_netgame_can_admit_unresponsive(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    assert model.add_live_netgame(
        _make_netgame("127.0.0.1", 5029),
        generation,
        allow_unresponsive=True,
    )
    assert not model.add_live_netgame(
        _make_netgame("127.0.0.1", 5029),
        generation,
        allow_unresponsive=True,
    )
    assert model.rowCount() == 1


def test_add_live_netgame_rejects_stale_generation(qapp):
    model = NetgameTableModel()
    stale = model.begin_query()
    current = model.begin_query()

    assert not model.add_live_netgame(_make_netgame(responsive=True), stale)
    assert model.rowCount() == 0

    assert model.add_live_netgame(_make_netgame(responsive=True), current)
    assert model.rowCount() == 1


def test_unique_netgames_deduplicates_identical_endpoints(qapp):
    first = _make_netgame("127.0.0.1", 5029)
    duplicate = _make_netgame("127.0.0.1", 5029)
    other = _make_netgame("127.0.0.1", 5030)

    assert unique_netgames([first, duplicate, other]) == [first, other]
    assert unique_netgames({}) == []


def test_on_server_list_ignores_stale_generation(qapp):
    model = NetgameTableModel()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, pool=pool)

    stale = model.begin_query()
    model.begin_query()

    window.on_server_list([_make_netgame(responsive=True)], model, stale)

    assert model.rowCount() == 0
    assert pool.started == []


def test_on_server_list_queries_unique_endpoints_and_shows_cached(qapp):
    model = NetgameTableModel()
    cache = NetgameCache()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, cache=cache, pool=pool)

    cached = _make_netgame("127.0.0.1", 5029)
    fresh = _make_netgame("127.0.0.1", 5030)
    duplicate = _make_netgame("127.0.0.1", 5029)

    cache.get_or_create(cached.key).serverinfo = object()

    generation = model.begin_query()
    window.on_server_list([cached, fresh, duplicate], model, generation)

    assert model.rowCount() == 1
    assert model.has_key(cached.key)
    assert len(pool.started) == 2
    assert {runnable.netgames[0].key for runnable in pool.started} == {
        cached.key,
        fresh.key,
    }
    assert all(runnable.target_model is model for runnable in pool.started)
    assert all(runnable.generation == generation for runnable in pool.started)


def test_on_server_list_hides_unresponsive_when_debug_off(qapp):
    model = NetgameTableModel()
    cache = NetgameCache()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, cache=cache, pool=pool)
    window.global_settings = {"devsettings": {"show_unresponsive_netgames": False}}

    responsive = _make_netgame("127.0.0.1", 5029)
    unresponsive = _make_netgame("127.0.0.1", 5030)
    cache.get_or_create(responsive.key).serverinfo = object()

    generation = model.begin_query()
    window.on_server_list([responsive, unresponsive], model, generation)

    assert model.rowCount() == 1
    assert model.has_key(responsive.key)
    assert not model.has_key(unresponsive.key)
    assert len(pool.started) == 2


def test_on_server_list_debug_admits_all_unique_endpoints(qapp):
    model = NetgameTableModel()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, pool=pool)
    window.global_settings = {"devsettings": {"show_unresponsive_netgames": True}}

    responsive = _make_netgame("127.0.0.1", 5029, responsive=True)
    unresponsive = _make_netgame("127.0.0.1", 5030)
    duplicate = _make_netgame("127.0.0.1", 5030)

    generation = model.begin_query()
    window.on_server_list([responsive, unresponsive, duplicate], model, generation)

    assert model.rowCount() == 2
    assert model.has_key(responsive.key)
    assert model.has_key(unresponsive.key)
    assert len(pool.started) == 2


def test_debug_row_updates_in_place_without_duplicate(qapp):
    model = NetgameTableModel()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, pool=pool)
    window.global_settings = {"devsettings": {"show_unresponsive_netgames": True}}

    discovered = _make_netgame("127.0.0.1", 5029)
    generation = model.begin_query()
    window.on_server_list([discovered], model, generation)
    assert model.rowCount() == 1

    result = _make_netgame("127.0.0.1", 5029, responsive=True)
    window.netgame_live_finish(result, model, generation)
    window.netgame_update_finish([result])

    assert model.rowCount() == 1
    assert model.netgames[0]._status.serverinfo is not None


def test_unanswered_debug_row_stays_visible_with_error(qapp):
    model = NetgameTableModel()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, pool=pool)
    window.global_settings = {"devsettings": {"show_unresponsive_netgames": True}}

    discovered = _make_netgame("127.0.0.1", 5029)
    generation = model.begin_query()
    window.on_server_list([discovered], model, generation)

    result = _make_netgame("127.0.0.1", 5029)
    window.netgame_live_finish(result, model, generation)
    window.netgame_update_finish([result])

    assert model.rowCount() == 1
    assert model.netgames[0]._status.has_error
    assert model.data(model.index(0, model.headers.index("Ping"))) is None


def test_manual_refresh_keeps_failed_rows(qapp):
    model = NetgameTableModel()
    pool = _DummyThreadPool()
    window = _bare_main_window(model, pool=pool)

    netgame = _make_netgame("127.0.0.1", 5029, responsive=True)
    generation = model.begin_query()
    assert model.add_live_netgame(netgame, generation)

    window.query_netgames([netgame])
    assert model.rowCount() == 1

    netgame.serverinfo = None
    netgame.playerinfo = None
    window.netgame_update_finish([netgame])

    assert model.rowCount() == 1
    assert model.netgames[0]._status.has_error


def test_askinfo_measures_serverinfo_round_trip(monkeypatch):
    query = srb2query.SRB2Query.__new__(srb2query.SRB2Query)
    query.send = lambda request: None
    received = iter([b"serverinfo", b"playerinfo"])
    query.recv = lambda: next(received)

    clock = iter([100.0, 100.042])
    monkeypatch.setattr(srb2query.time, "monotonic", lambda: next(clock))

    serverinfo = types.SimpleNamespace()
    playerinfo = types.SimpleNamespace()
    monkeypatch.setattr(srb2query, "ServerInfoPacket", lambda pkt: serverinfo)
    monkeypatch.setattr(srb2query, "PlayerInfoPacket", lambda pkt: playerinfo)

    result_serverinfo, result_playerinfo, ping = query.askinfo()

    assert result_serverinfo is serverinfo
    assert result_playerinfo is playerinfo
    assert ping == pytest.approx(42.0)


def test_askinfo_preserves_serverinfo_when_playerinfo_fails(monkeypatch):
    query = srb2query.SRB2Query.__new__(srb2query.SRB2Query)
    query.send = lambda request: None

    calls = []

    def recv():
        calls.append(None)
        if len(calls) == 1:
            return b"serverinfo"
        raise OSError("playerinfo timeout")

    query.recv = recv
    clock = iter([5.0, 5.035])
    monkeypatch.setattr(srb2query.time, "monotonic", lambda: next(clock))

    serverinfo = types.SimpleNamespace()
    monkeypatch.setattr(srb2query, "ServerInfoPacket", lambda pkt: serverinfo)

    result_serverinfo, result_playerinfo, ping = query.askinfo()

    assert result_serverinfo is serverinfo
    assert result_playerinfo is None
    assert ping == pytest.approx(35.0)


def test_netgame_query_stores_ping_and_allows_missing_playerinfo(monkeypatch):
    serverinfo = types.SimpleNamespace(filesneeded=[])

    class FakeQuery:
        def __init__(self, *args, **kwargs):
            pass

        def askinfo(self):
            return serverinfo, None, 42.0

    monkeypatch.setattr(srb2query, "SRB2Query", FakeQuery)
    netgame = Netgame("127.0.0.1", 5029)

    netgame.query()

    assert netgame.serverinfo is serverinfo
    assert netgame.playerinfo is None
    assert netgame.ping == pytest.approx(42.0)
    assert netgame.get("ping") == pytest.approx(42.0)


def test_netgame_status_proxies_ping(qapp):
    cache = NetgameCache()
    netgame = _make_netgame("127.0.0.1", 5029)
    status = cache.get_or_create(netgame.key)
    status.ping = 42.0

    netgame._status = status

    assert netgame.get("ping") == pytest.approx(42.0)


def test_ping_formatting_and_unknown_values_sort_last(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    slow = _make_netgame("127.0.0.1", 5030, responsive=True)
    slow.ping = 80
    fast = _make_netgame("127.0.0.1", 5029, responsive=True)
    fast.ping = 20
    unknown = _make_netgame("127.0.0.1", 5031, responsive=True)

    for netgame in (slow, unknown, fast):
        assert model.add_live_netgame(netgame, generation)

    ping_column = model.headers.index("Ping")
    assert model.netgames == [fast, slow, unknown]
    assert model.data(model.index(0, ping_column)) == "20 ms"
    assert model.data(model.index(1, ping_column)) == "80 ms"
    assert model.data(model.index(2, ping_column)) is None


def test_sort_by_name_and_direction(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    beta = _make_netgame("127.0.0.1", 5030, responsive=True, name_plain="Beta")
    alpha = _make_netgame("127.0.0.1", 5029, responsive=True, name_plain="Alpha")
    gamma = _make_netgame("127.0.0.1", 5031, responsive=True, name_plain="Gamma")

    for netgame in (beta, alpha, gamma):
        assert model.add_live_netgame(netgame, generation)

    name_column = model.headers.index("Name")
    model.sort(name_column, Qt.SortOrder.AscendingOrder)
    assert model.netgames == [alpha, beta, gamma]

    model.sort(name_column, Qt.SortOrder.DescendingOrder)
    assert model.netgames == [gamma, beta, alpha]


def test_live_status_update_resorts_and_preserves_persistent_index(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    slow = _make_netgame("127.0.0.1", 5030, responsive=True)
    fast = _make_netgame("127.0.0.1", 5029, responsive=True)
    assert model.add_live_netgame(slow, generation)
    assert model.add_live_netgame(fast, generation)

    persistent = QtCore.QPersistentModelIndex(
        model.index(0, model.headers.index("Name"))
    )
    assert persistent.row() == 0

    fast_status = NetgameStatus(fast.key, serverinfo=fast.serverinfo, ping=20)
    model.apply_status(fast.key, fast_status)
    assert model.netgames == [fast, slow]
    assert persistent.row() == 1

    slow_status = NetgameStatus(slow.key, serverinfo=slow.serverinfo, ping=10)
    model.apply_status(slow.key, slow_status)
    assert model.netgames == [slow, fast]
    assert persistent.row() == 0


def test_ping_update_fans_out_to_matching_rows_only(qapp):
    browse_model = NetgameTableModel()
    bookmark_model = NetgameTableModel()
    window = _bare_main_window(browse_model, bookmark_model=bookmark_model)

    browse_generation = browse_model.begin_query()
    bookmark_generation = bookmark_model.begin_query()

    result = _make_netgame("127.0.0.1", 5029, responsive=True)
    result.ping = 42
    bookmark_match = _make_netgame("127.0.0.1", 5029, responsive=True)
    bookmark_other = _make_netgame("127.0.0.1", 5030, responsive=True)

    assert browse_model.add_live_netgame(result, browse_generation)
    assert bookmark_model.add_live_netgame(bookmark_match, bookmark_generation)
    assert bookmark_model.add_live_netgame(bookmark_other, bookmark_generation)

    window.netgame_update_finish([result])

    ping_column = browse_model.headers.index("Ping")
    assert browse_model.data(browse_model.index(0, ping_column)) == "42 ms"

    match_row = next(
        row for row in range(bookmark_model.rowCount())
        if bookmark_model.getNetgameByRow(row).key == result.key
    )
    other_row = next(
        row for row in range(bookmark_model.rowCount())
        if bookmark_model.getNetgameByRow(row).key == bookmark_other.key
    )
    assert bookmark_model.data(bookmark_model.index(match_row, ping_column)) == "42 ms"
    assert bookmark_model.data(bookmark_model.index(other_row, ping_column)) is None


def test_netgame_table_has_compact_five_column_layout(qapp):
    model = NetgameTableModel()

    assert model.headers == ["Status", "Name", "Gametype", "Players", "Ping"]
    assert model.columnCount() == 5
    for removed in ("Version", "Room", "Origin"):
        assert removed not in model.headers


def test_players_cell_formats_live_counts_and_blanks_incomplete(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    complete = _make_netgame("127.0.0.1", 5029, responsive=True)
    complete.serverinfo = types.SimpleNamespace(numberofplayer=3, maxplayer=8)
    missing_max = _make_netgame("127.0.0.1", 5030, responsive=True)
    missing_max.serverinfo = types.SimpleNamespace(numberofplayer=3)
    missing_current = _make_netgame("127.0.0.1", 5031, responsive=True)
    missing_current.serverinfo = types.SimpleNamespace(maxplayer=8)

    for netgame in (complete, missing_max, missing_current):
        assert model.add_live_netgame(netgame, generation)

    players_column = model.headers.index("Players")
    rows = {
        netgame.url: model.data(model.index(row, players_column))
        for row, netgame in enumerate(model.netgames)
    }
    assert rows[complete.url] == "3/8"
    assert rows[missing_max.url] is None
    assert rows[missing_current.url] is None


def test_players_sort_uses_current_then_max_and_unknown_last(qapp):
    model = NetgameTableModel()
    generation = model.begin_query()

    two_of_eight = _make_netgame("127.0.0.1", 5029, responsive=True)
    two_of_eight.serverinfo = types.SimpleNamespace(numberofplayer=2, maxplayer=8)
    two_of_twelve = _make_netgame("127.0.0.1", 5030, responsive=True)
    two_of_twelve.serverinfo = types.SimpleNamespace(numberofplayer=2, maxplayer=12)
    five_of_eight = _make_netgame("127.0.0.1", 5031, responsive=True)
    five_of_eight.serverinfo = types.SimpleNamespace(numberofplayer=5, maxplayer=8)
    unknown = _make_netgame("127.0.0.1", 5032, responsive=True)

    for netgame in (five_of_eight, unknown, two_of_twelve, two_of_eight):
        assert model.add_live_netgame(netgame, generation)

    players_column = model.headers.index("Players")
    model.sort(players_column, Qt.SortOrder.AscendingOrder)
    assert model.netgames == [two_of_eight, two_of_twelve, five_of_eight, unknown]

    model.sort(players_column, Qt.SortOrder.DescendingOrder)
    assert model.netgames == [five_of_eight, two_of_twelve, two_of_eight, unknown]


def test_row_tooltip_prefers_live_values_and_omits_empty_room(qapp):
    netgame = _make_netgame(
        "127.0.0.1",
        5029,
        responsive=True,
        name_plain="Master Name",
        gametype="Coop",
        game="SRB2",
        version="2.2.15",
        room="",
        origin="https://ms.example/",
    )
    netgame.serverinfo = types.SimpleNamespace(
        servername="Live Name",
        gametypename="Race",
        version="2.2.99",
        application="SRB2",
        numberofplayer=2,
        maxplayer=8,
    )
    model = NetgameTableModel(netgames=[netgame])

    tooltip = model.data(
        model.index(0, model.headers.index("Name")),
        Qt.ItemDataRole.ToolTipRole,
    )

    assert tooltip.splitlines() == [
        "IP: 127.0.0.1:5029",
        "Game: SRB2",
        "Version: 2.2.99",
        "Origin: https://ms.example/",
    ]
    assert model.data(model.index(0, model.headers.index("Name"))) == "Live Name"
    assert model.data(model.index(0, model.headers.index("Gametype"))) == "Race"
    assert model.data(model.index(0, model.headers.index("Players"))) == "2/8"


def test_row_tooltip_includes_room_and_bracketed_ipv6(qapp):
    netgame = _make_netgame(
        "2001:db8::1",
        5029,
        responsive=True,
        name_plain="Master Name",
        gametype="Coop",
        game="SRB2",
        version="2.2.15",
        room="Room A",
        origin="https://ms.example/",
    )
    model = NetgameTableModel(netgames=[netgame])

    tooltip = model.data(
        model.index(0, model.headers.index("Gametype")),
        Qt.ItemDataRole.ToolTipRole,
    )

    assert tooltip.splitlines() == [
        "IP: [2001:db8::1]:5029",
        "Game: SRB2",
        "Version: 2.2.15",
        "Room: Room A",
        "Origin: https://ms.example/",
    ]


def test_status_cell_keeps_short_availability_tooltip(qapp):
    netgame = _make_netgame("127.0.0.1", 5029, responsive=True)
    netgame._status = NetgameStatus(netgame.key, serverinfo=netgame.serverinfo)
    model = NetgameTableModel(netgames=[netgame])

    tooltip = model.data(
        model.index(0, model.headers.index("Status")),
        Qt.ItemDataRole.ToolTipRole,
    )

    assert tooltip == "Available"
    assert "IP:" not in tooltip


def test_live_metadata_fans_out_to_matching_rows_only(qapp):
    browse_model = NetgameTableModel()
    bookmark_model = NetgameTableModel()
    window = _bare_main_window(browse_model, bookmark_model=bookmark_model)

    browse_generation = browse_model.begin_query()
    bookmark_generation = bookmark_model.begin_query()

    result = _make_netgame("127.0.0.1", 5029)
    result.serverinfo = types.SimpleNamespace(
        servername="Live Name",
        gametypename="Race",
        version="2.2.99",
        application="SRB2",
        numberofplayer=3,
        maxplayer=8,
    )
    result.ping = 42
    bookmark_match = _make_netgame("127.0.0.1", 5029, responsive=True,
                                   name_plain="Old Name", gametype="Coop",
                                   version="2.2.15", game="SRB2")
    bookmark_other = _make_netgame("127.0.0.1", 5030, responsive=True,
                                   name_plain="Other Name", gametype="Match",
                                   version="2.2.14", game="SRB2")

    assert browse_model.add_live_netgame(result, browse_generation)
    assert bookmark_model.add_live_netgame(bookmark_match, bookmark_generation)
    assert bookmark_model.add_live_netgame(bookmark_other, bookmark_generation)

    window.netgame_update_finish([result])

    name_column = browse_model.headers.index("Name")
    gametype_column = browse_model.headers.index("Gametype")
    players_column = browse_model.headers.index("Players")

    assert browse_model.data(browse_model.index(0, name_column)) == "Live Name"
    assert browse_model.data(browse_model.index(0, gametype_column)) == "Race"
    assert browse_model.data(browse_model.index(0, players_column)) == "3/8"

    match_row = next(
        row for row in range(bookmark_model.rowCount())
        if bookmark_model.getNetgameByRow(row).key == result.key
    )
    other_row = next(
        row for row in range(bookmark_model.rowCount())
        if bookmark_model.getNetgameByRow(row).key == bookmark_other.key
    )

    assert bookmark_model.data(bookmark_model.index(match_row, name_column)) == "Live Name"
    assert bookmark_model.data(bookmark_model.index(match_row, gametype_column)) == "Race"
    assert bookmark_model.data(bookmark_model.index(match_row, players_column)) == "3/8"
    assert bookmark_model.data(bookmark_model.index(other_row, name_column)) == "Other Name"
    assert bookmark_model.data(bookmark_model.index(other_row, gametype_column)) == "Match"
    assert bookmark_model.data(bookmark_model.index(other_row, players_column)) is None
    assert bookmark_model.rowCount() == 2


def _selection_window(server_count=2):
    from ll_main import MainWindow

    window = MainWindow.__new__(MainWindow)
    window.ms_model = MasterServerTableModel()
    for row in range(server_count):
        window.ms_model.appendMasterserver(
            {
                "servername": f"S{row}",
                "url": f"https://example.test/{row}",
                "api": "snitch",
            }
        )

    window.current_ms = None
    window.current_netgame_table_model = NetgameTableModel()
    window.netgame_bookmark_model = NetgameTableModel()
    window.netgame_cache = NetgameCache()
    window.thread_pool = _DummyThreadPool()
    window.global_settings = {"current_ms": 0, "devsettings": {}}

    table = QtWidgets.QTableView()
    combo = QtWidgets.QComboBox()
    combo.setModel(window.ms_model)
    combo.currentIndexChanged.connect(window.change_current_ms)
    window.ui = types.SimpleNamespace(
        BrowseNetgameTable=table,
        BrowseMSCombobox=combo,
        MSStatusLabel=QtWidgets.QLabel(),
        MasterServersTable=types.SimpleNamespace(resizeColumnsToContents=lambda: None),
    )
    return window


def test_change_current_ms_queries_uninitialized_once(qapp):
    window = _selection_window(2)
    first = window.ms_model.get_NetgameTableModel(0)
    second = window.ms_model.get_NetgameTableModel(1)

    window.change_current_ms(0)
    assert first.initialized
    assert len(window.thread_pool.started) == 1
    assert window.current_ms is window.ms_model.master_servers[0]
    assert window.global_settings["current_ms"] == 0

    window.change_current_ms(1)
    assert second.initialized
    assert len(window.thread_pool.started) == 2
    assert window.current_ms is window.ms_model.master_servers[1]
    assert window.global_settings["current_ms"] == 1

    window.change_current_ms(0)
    assert len(window.thread_pool.started) == 2
    assert window.global_settings["current_ms"] == 0


def test_failed_auto_query_does_not_requery_on_reselect(qapp):
    window = _selection_window(2)
    model = window.ms_model.get_NetgameTableModel(0)

    window.change_current_ms(0)
    assert len(window.thread_pool.started) == 1

    # Simulate the auto-query completing without results.
    window.on_server_list({}, model, model.query_generation)
    window.change_current_ms(1)
    window.change_current_ms(0)

    assert len(window.thread_pool.started) == 2


def test_change_current_ms_rejects_invalid_row(qapp):
    window = _selection_window(2)
    window.current_ms = window.ms_model.master_servers[0]

    window.change_current_ms(-1)
    assert window.current_ms is None
    assert window.thread_pool.started == []

    window.change_current_ms(99)
    assert window.current_ms is None
    assert window.thread_pool.started == []


def test_restore_selection_clamps_saved_index(qapp):
    window = _selection_window(3)
    window.global_settings["current_ms"] = 99

    row = window._restore_master_server_selection()

    assert row == 2
    assert window.current_ms is window.ms_model.master_servers[2]
    assert window.global_settings["current_ms"] == 2
    assert len(window.thread_pool.started) == 1
    assert window.ui.BrowseMSCombobox.currentIndex() == 2

    window.global_settings["current_ms"] = -4
    assert window._restore_master_server_selection() == 0
    assert window.global_settings["current_ms"] == 0
    assert len(window.thread_pool.started) == 2

    window.global_settings["current_ms"] = "bogus"
    assert window._restore_master_server_selection() == 0
    assert len(window.thread_pool.started) == 2


def test_restore_selection_without_master_servers_stays_empty(qapp):
    window = _selection_window(0)

    assert window._restore_master_server_selection() is None
    assert window.current_ms is None
    assert window.current_netgame_table_model.rowCount() == 0
    assert window.thread_pool.started == []
    assert window.ui.BrowseMSCombobox.currentIndex() == -1


def test_load_ms_list_restores_saved_index_and_queries_once(qapp):
    window = _selection_window(0)
    window.config = types.SimpleNamespace(
        load_master_servers=lambda: [
            {
                "servername": f"S{row}",
                "url": f"https://example.test/{row}",
                "api": "snitch",
            }
            for row in range(3)
        ]
    )
    window.global_settings["current_ms"] = 7

    window.load_ms_list()

    assert window.ms_model.rowCount() == 3
    assert window.ui.BrowseMSCombobox.currentIndex() == 2
    assert window.current_ms is window.ms_model.master_servers[2]
    assert window.global_settings["current_ms"] == 2
    assert len(window.thread_pool.started) == 1


def test_selected_netgame_resolves_from_current_model(qapp):
    window = _selection_window(1)
    model = window.ms_model.get_NetgameTableModel(0)
    generation = model.begin_query()
    netgame = _make_netgame("127.0.0.1", 5029, responsive=True)
    assert model.add_live_netgame(netgame, generation)

    window.current_netgame_table_model = model
    table = QtWidgets.QTableView()
    table.setModel(model)
    table.selectRow(0)

    assert not hasattr(window, "master_server_list")
    assert window._selected_netgame_for_table(table) is netgame


def test_join_uses_selected_netgame_from_current_model(qapp, monkeypatch):
    import ll_main

    window = _selection_window(1)
    model = window.ms_model.get_NetgameTableModel(0)
    generation = model.begin_query()
    netgame = _make_netgame("127.0.0.1", 5029, responsive=True)
    assert model.add_live_netgame(netgame, generation)

    window.current_netgame_table_model = model
    window.ui.BrowseNetgameTable.setModel(model)
    window.ui.BrowseNetgameTable.selectRow(0)
    window.get_client_launch_command = lambda: ["srb2"]

    launched = []
    monkeypatch.setattr(ll_main.subprocess, "Popen", lambda args: launched.append(args))

    window.join_selected_netgame_browse()

    assert launched == [["srb2", "-connect", "127.0.0.1:5029"]]
