from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

import networking.ms_query as ms_query

MASTER_SERVER_TYPES = {
    "snitch": ms_query.SnitchV1MasterServer,
    "v1": ms_query.SRB2HTTPMasterServer,
    "kartv2": ms_query.SRB2KartMasterServer,
}

MASTER_SERVER_APIS = (
    ("LiquidMS Snitch", "snitch"),
    ("SRB2 MS", "v1"),
    ("SRB2Kart/Ring Racers MS", "kartv2"),
)

DEFAULT_MASTER_SERVER = {
    "servername": "weissblatt.cc Snitch",
    "url": "https://ms.weissblatt.cc/liquidms/snitch/",
    "api": "snitch",
}

MASTER_SERVER_ROWS_MIME = "application/x-liquidlauncher-master-server-rows"

def make_master_server(data):
    if isinstance(data, ms_query.MasterServer):
        return data

    values = dict(data)
    api = str(values.get("api", "")).lower()
    server_type = MASTER_SERVER_TYPES.get(api)
    if server_type is None:
        raise ValueError(f"Unknown master server API: {api!r}")

    values["api"] = api
    return server_type(**values)


class MasterServerAPIDelegate(QtWidgets.QItemDelegate):

    def __init__(self, parent=None):
        super(MasterServerAPIDelegate, self).__init__(parent=parent)

    def createEditor(self, parent, option, index):
        w_api = QtWidgets.QComboBox(parent)

        for label, api in MASTER_SERVER_APIS:
            w_api.addItem(label, api)

        return w_api

    def setEditorData(self, editor, index):
        api = index.data(Qt.ItemDataRole.EditRole)
        position = editor.findData(api)
        editor.setCurrentIndex(position if position >= 0 else 0)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentData(), Qt.ItemDataRole.EditRole)

class MasterServerTableModel(QtCore.QAbstractTableModel):
    """ This class displays a table towards Qt,
        but represents an internal collection of
        MasterServer objects.

        Saving settings will trigger a config dump of
        this table's content and subsequent recreation
        of the MasterServer objects needed to query. 
    """

    def __init__(self, parent=None, master_servers=None, *args):

        super(MasterServerTableModel, self).__init__(parent=parent)

        self.master_servers = master_servers or []
        self.netgame_table_models = []

        self.column_fields = [
            "servername",
            "url",
            "api",
        ]

        pass
    
    def export(self):
        return [
            {field: getattr(ms, field) for field in self.column_fields}
            for ms in self.master_servers
        ]

    def insertMasterserver(self, row, mserver):
        master_server = make_master_server(mserver)
        row = max(0, min(row, len(self.master_servers)))

        self.beginInsertRows(QtCore.QModelIndex(), row, row)
        self.master_servers.insert(row, master_server)
        self.netgame_table_models.insert(row, NetgameTableModel())
        self.endInsertRows()

    def appendMasterserver(self, mserver):
        last_row = self.rowCount()
        self.insertMasterserver(last_row,mserver)

    def getMasterserverByIndex(self, index):
        return self.master_servers[index.row()]

    def getMasterserverByRow(self, row):
        if row in range(len(self.master_servers)):
            return self.master_servers[row]
        return None

    def get_NetgameTableModel(self, index):
        return self.netgame_table_models[index]

    def insertRows(self, position, rows=1, index=QtCore.QModelIndex()):
        """ Insert a row into the model. """
        if rows <= 0:
            return False

        position = max(0, min(position, len(self.master_servers)))
        self.beginInsertRows(QtCore.QModelIndex(), position, position + rows - 1)

        for offset in range(rows):
            row = position + offset
            self.master_servers.insert(row, make_master_server(DEFAULT_MASTER_SERVER))
            self.netgame_table_models.insert(row, NetgameTableModel())

        self.endInsertRows()
        return True

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        """ Depending on the index and role given, return data. If not
            returning data, return None (PySide equivalent of QT's
            "invalid QVariant").
        """
        if not index.isValid():
            return None

        if not 0 <= index.row() < len(self.master_servers):
            return None

        if not 0 <= index.column() < len(self.column_fields):
            return None

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            field = self.column_fields[index.column()]
            return getattr(self.master_servers[index.row()], field, None)

        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled

        flags = super().flags(index)
        if 0 <= index.column() < len(self.column_fields):
            flags |= Qt.ItemFlag.ItemIsEditable
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        return flags

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def supportedDragActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return [MASTER_SERVER_ROWS_MIME]

    def mimeData(self, indexes):
        data = QtCore.QMimeData()
        data.setData(MASTER_SERVER_ROWS_MIME, b"")
        return data

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        """ Adjust the data (set it to <value>) depending on the given
            index and role.
        """

        print(f"[MSTableModel]: setData({index}, {value})")

        if role != Qt.ItemDataRole.EditRole:
            return False

        if not index.isValid() or not 0 <= index.row() < len(self.master_servers):
            return False

        if not 0 <= index.column() < len(self.column_fields):
            return False

        ms = self.master_servers[index.row()]

        if index.column() == 0:
            ms.servername = value
        elif index.column() == 1:
            ms.url = value
        elif index.column() == 2:
            api = str(value).lower()
            server_type = MASTER_SERVER_TYPES.get(api)
            if server_type is None:
                return False
            ms.api = api
            ms.__class__ = server_type

        self.dataChanged.emit(index, index, [])
        return True

    def removeRows(self, row, count, parent=QtCore.QModelIndex()):
        if row < 0 or count <= 0 or row >= len(self.master_servers):
            return False

        count = min(count, len(self.master_servers) - row)
        self.beginRemoveRows(QtCore.QModelIndex(), row, row + count - 1)
        self.master_servers[row:(row+count)] = []
        self.netgame_table_models[row:(row+count)] = []
        self.endRemoveRows()
        return True

    def removeRow(self, row, parent=QtCore.QModelIndex()):
        return self.removeRows(row,1,parent)

    def moveRows(self, sourceParent, sourceRow, count, destinationParent, destinationChild):
        if sourceParent.isValid() or destinationParent.isValid():
            return False

        if count <= 0 or sourceRow < 0:
            return False

        if sourceRow + count > len(self.master_servers):
            return False

        if destinationChild < 0 or destinationChild > len(self.master_servers):
            return False

        if sourceRow <= destinationChild <= sourceRow + count:
            return False

        if not self.beginMoveRows(
            sourceParent,
            sourceRow,
            sourceRow + count - 1,
            destinationParent,
            destinationChild,
        ):
            return False

        insert_at = (
            destinationChild - count
            if destinationChild > sourceRow
            else destinationChild
        )

        moved_servers = self.master_servers[sourceRow:sourceRow + count]
        moved_models = self.netgame_table_models[sourceRow:sourceRow + count]

        del self.master_servers[sourceRow:sourceRow + count]
        del self.netgame_table_models[sourceRow:sourceRow + count]

        self.master_servers[insert_at:insert_at] = moved_servers
        self.netgame_table_models[insert_at:insert_at] = moved_models

        self.endMoveRows()
        return True

    def headerData(self, section, orientation, role):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return ["Title", "URL", "API"][section]
        return super().headerData(section, orientation, role)

    def columnCount(self, index):
        return 3

    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self.master_servers)



_STATUS_ICON_CACHE = {}


def _status_icon(kind):
    """Return a status icon, creating it after the Qt resources are loaded.

    The icons cannot be built at import time: ll_models is imported before
    ui.ui_main (which imports ll_rc), so QIcon would cache a null icon.
    """
    icon = _STATUS_ICON_CACHE.get(kind)
    if icon is None or icon.isNull():
        icon = QtGui.QIcon(f":/assets/img/icons/network-{kind}.png")
        if not icon.isNull():
            _STATUS_ICON_CACHE[kind] = icon
    return icon


def unique_netgames(netgames):
    """Return *netgames* with duplicate IP/port endpoints removed.

    Order is preserved; the first netgame for a given :class:`NetgameKey`
    wins.  Entries that are not Netgame objects are ignored.
    """
    unique = []
    seen = set()

    for netgame in netgames or []:
        if not isinstance(netgame, ms_query.Netgame):
            continue

        key = getattr(netgame, "key", None)
        if key in seen:
            continue

        seen.add(key)
        unique.append(netgame)

    return unique


class NetgameTableModel(QtCore.QAbstractTableModel):

    column_fields = ("status", "name", "game", "gametype", "players", "ping")
    headers = ["Status", "Name", "Game", "Gametype", "Players", "Ping"]

    def __init__(self, parent=None, netgames=None, *args):
        super(NetgameTableModel, self).__init__(parent=parent)
        
        self.query_generation = 0
        self.initialized = False

        self._sort_column = self.headers.index("Ping")
        self._sort_order = Qt.SortOrder.AscendingOrder
        self.netgames = self._sorted_netgames(netgames or [])

        pass

    def begin_query(self):
        """Start a new query generation and clear the table.

        The table is marked initialized as soon as a query starts, so a
        failed query does not cause the next selection to re-query.

        Returns the generation that results from this query must carry.
        """
        self.initialized = True
        self.query_generation += 1
        self.replaceNetgames([])
        return self.query_generation

    def is_current_generation(self, generation):
        return generation is None or generation == self.query_generation

    def has_key(self, key):
        return any(getattr(netgame, "key", None) == key for netgame in self.netgames)

    @staticmethod
    def _serverinfo(netgame):
        getter = getattr(netgame, "get", None)
        if callable(getter):
            return getter("serverinfo")
        return getattr(netgame, "serverinfo", None)

    @staticmethod
    def _ping_value(netgame):
        getter = getattr(netgame, "get", None)
        value = getter("ping") if callable(getter) else getattr(netgame, "ping", None)
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _field_value(netgame, field):
        getter = getattr(netgame, "get", None)
        if callable(getter):
            return getter(field)
        return getattr(netgame, field, None)

    @staticmethod
    def _master_value(netgame, field):
        values = getattr(netgame, "__dict__", None)
        if isinstance(values, dict) and field in values:
            return values[field]
        return getattr(netgame, field, None)

    @classmethod
    def _live_value(cls, netgame, field):
        serverinfo = cls._serverinfo(netgame)
        if serverinfo is None:
            return None
        if isinstance(serverinfo, dict):
            return serverinfo.get(field)
        return getattr(serverinfo, field, None)

    @classmethod
    def _display_name(cls, netgame):
        live = cls._live_value(netgame, "servername")
        if live:
            return live
        return (cls._master_value(netgame, "name_plain")
                or cls._master_value(netgame, "name"))

    @classmethod
    def _display_gametype(cls, netgame):
        live = cls._live_value(netgame, "gametypename")
        if live:
            return live
        # Fall back to numeric gametype
        live = cls._live_value(netgame, "gametype")
        if live:
            return f"Unknown ({live})"
        return cls._master_value(netgame, "gametype")

    @classmethod
    def _player_counts(cls, netgame):
        current = cls._live_value(netgame, "numberofplayer")
        maximum = cls._live_value(netgame, "maxplayer")
        if current is None or maximum is None:
            return None
        try:
            return int(current), int(maximum)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _row_tooltip(cls, netgame):
        ip = getattr(netgame, "url", None)
        if not ip:
            ip = f"{cls._master_value(netgame, 'ip')}:{cls._master_value(netgame, 'port')}"

        game = (cls._live_value(netgame, "game")
                or cls._live_value(netgame, "application")
                or cls._master_value(netgame, "game")
                or "")
        version = (cls._live_value(netgame, "version")
                   or cls._master_value(netgame, "version")
                   or "")
        room = cls._master_value(netgame, "room")
        origin = cls._master_value(netgame, "origin")

        lines = [f"IP: {ip}", f"Game: {game}", f"Version: {version}"]
        if room not in (None, ""):
            lines.append(f"Room: {room}")
        lines.append(f"Origin: {'' if origin is None else origin}")
        return "\n".join(lines)

    def _sort_value(self, netgame, field):
        if field == "status":
            status = getattr(netgame, "_status", None)
            if status is not None and status.is_ready and status.serverinfo is not None:
                return (0, 0)
            if status is not None and status.has_error:
                return (2, 0)
            return (1, 0)

        if field == "ping":
            ping = self._ping_value(netgame)
            if ping is None:
                return (1, 0.0)
            return (0, ping)

        if field == "players":
            counts = self._player_counts(netgame)
            if counts is None:
                return (1, 0, 0)
            return (0, counts[0], counts[1])

        if field == "name":
            value = self._display_name(netgame)
        elif field == "gametype":
            value = self._display_gametype(netgame)
        else:
            value = self._field_value(netgame, field)

        text = "" if value is None else str(value)
        return (1, "") if text == "" else (0, text.casefold())

    def _sorted_netgames(self, netgames):
        netgames = list(netgames)
        if not 0 <= self._sort_column < len(self.column_fields):
            return netgames

        field = self.column_fields[self._sort_column]
        reverse = self._sort_order == Qt.SortOrder.DescendingOrder

        if field == "ping":
            known = []
            unknown = []
            for netgame in netgames:
                ping = self._ping_value(netgame)
                if ping is None:
                    unknown.append(netgame)
                else:
                    known.append((ping, netgame))
            known.sort(key=lambda item: item[0], reverse=reverse)
            return [netgame for _, netgame in known] + unknown

        if field == "players":
            known = []
            unknown = []
            for netgame in netgames:
                counts = self._player_counts(netgame)
                if counts is None:
                    unknown.append(netgame)
                else:
                    known.append((counts, netgame))
            known.sort(key=lambda item: item[0], reverse=reverse)
            return [netgame for _, netgame in known] + unknown

        return sorted(
            netgames,
            key=lambda netgame: self._sort_value(netgame, field),
            reverse=reverse,
        )

    def _reorder(self):
        if len(self.netgames) < 2:
            return

        old_order = list(self.netgames)
        new_order = self._sorted_netgames(old_order)
        if new_order == old_order:
            return

        old_indexes = self.persistentIndexList()
        new_positions = {id(netgame): row for row, netgame in enumerate(new_order)}
        new_indexes = []
        for index in old_indexes:
            row = index.row()
            target = new_positions.get(id(old_order[row])) if 0 <= row < len(old_order) else None
            if target is None:
                new_indexes.append(QtCore.QPersistentModelIndex())
            else:
                new_indexes.append(self.index(target, index.column()))

        self.layoutAboutToBeChanged.emit()
        self.netgames = new_order
        self.changePersistentIndexList(old_indexes, new_indexes)
        self.layoutChanged.emit()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if not 0 <= column < len(self.column_fields):
            return
        try:
            order = Qt.SortOrder(order)
        except (TypeError, ValueError):
            order = Qt.SortOrder.AscendingOrder
        self._sort_column = column
        self._sort_order = order
        self._reorder()

    @property
    def sort_column(self):
        return self._sort_column

    @property
    def sort_order(self):
        return self._sort_order

    def add_live_netgame(self, netgame, generation=None, allow_unresponsive=False):
        """Admit a live result into this table.

        Rows are only added for responsive netgames, once per endpoint, and
        only when the result belongs to the current query generation.
        ``allow_unresponsive`` admits discovered endpoints that have not
        answered a query yet. Returns True when a row was inserted.
        """
        if not self.is_current_generation(generation):
            return False

        if not allow_unresponsive and self._serverinfo(netgame) is None:
            return False

        key = getattr(netgame, "key", None)
        if key is not None and self.has_key(key):
            return False

        self.appendNetgame(netgame)
        return True

    def insertNetgame(self, row, netgame):

        if not isinstance(netgame, ms_query.Netgame):
            netgame = ms_query.Netgame(**netgame)

        row = max(0, min(row, len(self.netgames)))
        self.beginInsertRows(QtCore.QModelIndex(), row, row)
        self.netgames.insert(row, netgame)
        self.endInsertRows()
        self._reorder()

    def appendNetgame(self, netgame):
        last_row = self.rowCount()
        self.insertNetgame(last_row,netgame)

    def removeRows(self, row, count, parent=QtCore.QModelIndex()):
        if parent.isValid() or row < 0 or count <= 0 or row + count > len(self.netgames):
            return False
        self.beginRemoveRows(parent, row, row + count - 1)
        del self.netgames[row:row + count]
        self.endRemoveRows()
        return True

    def replaceNetgames(self, new_netgames):
        self.beginResetModel()
        self.netgames = self._sorted_netgames(new_netgames if new_netgames is not None else [])
        self.endResetModel()

    def _emit_key_changed(self, key):
        for row in range(len(self.netgames)):
            netgame = self.netgames[row]
            if getattr(netgame, "key", None) == key:
                self.dataChanged.emit(
                    self.index(row, 0),
                    self.index(row, self.columnCount() - 1),
                )

    def status_changed(self, key):
        """Re-sort and repaint the rows whose netgame matches *key*."""
        self._reorder()
        self._emit_key_changed(key)

    def apply_status(self, key, status):
        """Attach a shared NetgameStatus to every row with *key* and repaint it."""
        matched = False
        for netgame in self.netgames:
            if getattr(netgame, "key", None) != key:
                continue
            netgame._status = status
            matched = True

        if not matched:
            return

        self._reorder()
        self._emit_key_changed(key)

    def getNetgameByIndex(self, index):
        return self.netgames[index.row()]

    def getNetgameByRow(self, row):
        if row in range(len(self.netgames)):
            return self.netgames[row]
        return None



    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        """ Depending on the index and role given, return data. If not
            returning data, return None (PySide equivalent of QT's
            "invalid QVariant").
        """
        if not index.isValid():
            return None

        if not 0 <= index.row() < len(self.netgames):
            return None

        if not 0 <= index.column() < len(self.headers):
            return None

        netgame = self.netgames[index.row()]
        column = index.column()

        if column == 0:   # Status icon
            status = getattr(netgame, "_status", None)
            if status is not None and status.is_ready and status.serverinfo is not None:
                kind, tooltip = "good", "Available"
            elif status is not None and status.has_error:
                kind, tooltip = "error", "Unreachable"
            else:
                kind, tooltip = "idle", "Connection unknown"

            if role == Qt.ItemDataRole.DecorationRole:
                return _status_icon(kind)
            if role == Qt.ItemDataRole.ToolTipRole:
                return tooltip
            return None

        if role == Qt.ItemDataRole.ToolTipRole:
            return self._row_tooltip(netgame)

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            field = self.column_fields[column]
            if field == "name":
                return self._display_name(netgame)
            if field == "game":
                return netgame.get("game")
            if field == "gametype":
                return self._display_gametype(netgame)
            if field == "players":
                counts = self._player_counts(netgame)
                return None if counts is None else f"{counts[0]}/{counts[1]}"
            if field == "ping":
                ping = self._ping_value(netgame)
                return None if ping is None else f"{round(ping)} ms"
            return self._field_value(netgame, field)

        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (orientation == Qt.Orientation.Horizontal
                and role == Qt.ItemDataRole.DisplayRole
                and 0 <= section < len(self.headers)):
            return self.headers[section]
        return super().headerData(section, orientation, role)

    def columnCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self.headers)

    def rowCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self.netgames)



class GamefileListModel(QtCore.QAbstractListModel):

    def __init__(self, parent, files=None, *args):
        super(GamefileListModel, self).__init__(parent=parent)

        self.files = files or []

        pass

    def data(self, index, role):
        
        if role == Qt.DisplayRole:
            status, text = self.files[index.row()]
            return 

        return self.files

    def rowCount(self, index):
        return len(self.files)