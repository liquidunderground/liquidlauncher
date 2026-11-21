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

    column_fields = ("status", "name", "gametype", "version", "room", "origin")

    def __init__(self, parent=None, netgames=None, *args):
        super(NetgameTableModel, self).__init__(parent=parent)
        
        self.netgames = netgames or []
        self.query_generation = 0

        self.headers = ["Status", "Name", "Gametype", "Version", "Room", "Origin"]

        pass

    def begin_query(self):
        """Start a new query generation and clear the table.

        Returns the generation that results from this query must carry.
        """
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

    def add_live_netgame(self, netgame, generation=None):
        """Admit a live result into this table.

        Rows are only added for responsive netgames, once per endpoint, and
        only when the result belongs to the current query generation.
        Returns True when a row was inserted.
        """
        if not self.is_current_generation(generation):
            return False

        if self._serverinfo(netgame) is None:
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
        self.netgames = new_netgames if new_netgames is not None else []
        self.endResetModel()

    def status_changed(self, key):
        """Emit dataChanged for the status column of rows whose netgame matches *key*."""
        for row in range(len(self.netgames)):
            netgame = self.netgames[row]
            if getattr(netgame, "key", None) == key:
                top_left = self.index(row, 0)
                bottom_right = self.index(row, 0)
                self.dataChanged.emit(top_left, bottom_right)

    def apply_status(self, key, status):
        """Attach a shared NetgameStatus to every row with *key* and repaint it."""
        for row in range(len(self.netgames)):
            netgame = self.netgames[row]
            if getattr(netgame, "key", None) != key:
                continue
            netgame._status = status
            self.dataChanged.emit(
                self.index(row, 0),
                self.index(row, self.columnCount() - 1),
            )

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

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            field = self.column_fields[column]
            if field == "name":
                return netgame.get("name_plain") or netgame.get("name")
            return netgame.get(field)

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