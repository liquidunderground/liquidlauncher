import json
import os
import platform
import sys
import shlex
import webbrowser
from datetime import date
from pathlib import Path

import subprocess32 as subprocess # Keep things drop-in
from PySide6 import QtGui, QtCore, QtWidgets
from PySide6.QtWidgets import QDialog, QFileDialog, QMenu, QInputDialog, QDialogButtonBox, QMessageBox
from PySide6.QtCore import Signal

import char_text
from ll_threading import *
import ll_config
import ll_models
from networking.ms_query import Netgame
from networking.netgame_cache import NetgameCache
import networking.modsource as Modsource
from ui.ui_main import *
from ui.netgamedialog import NetgameDialog
from ll_info import product_version as versionString
from ll_info import set_http_header


class MainWindow(QMainWindow):
    """
    # Emits instance of Mod() class from self.mods_list
    mod_description_sig = Signal(object)
    # Emits self.mods_list
    mod_list_sig = Signal(str, int)
    # Emits bool, telling QThread to query the master server
    query_ms_sig = Signal(bool)
    query_ms_rooms_sig = Signal(str)
    # Emits mod download URL string
    download_mod_url_sig = Signal(str)
    # Emits mod download filepath
    download_mod_path_sig = Signal(str)
    # Emits URL for RSS query
    load_rss_sig = Signal(str)
    """
    

    def __init__(self, app):
        super().__init__()
        
        # Hook up global thread pool and connect necessary "bus" signals
        self.thread_pool = QtCore.QThreadPool.globalInstance()
        # RSS news Feed signal
        ll_signalbus.news_load_finish.connect(self.news_load_finish)
        # Connect Table row updater
        ll_signalbus.netgame_update_finish.connect(self.netgame_update_finish)
        ll_signalbus.netgame_live_finish.connect(self.netgame_live_finish)
        ll_signalbus.mod_list_fetch_finish.connect(self.add_mods_to_list)
        ll_signalbus.netgame_list_fetch_finish.connect(self.on_server_list)
        ll_signalbus.alert.connect(lambda kwargs: self.alert(**kwargs))

        # Qt Models for UI sync
        self.rss_model = QtGui.QStandardItemModel()
        self.ms_model = ll_models.MasterServerTableModel()
        #self.ms_model = QtGui.QStandardItemModel()
        # Each Master Server contains it's own Netgame Table. This points to the one currently used by the GUI
        self.current_ms = None
        self.current_netgame_table_model = ll_models.NetgameTableModel()
        self.netgame_bookmark_model = ll_models.NetgameTableModel()
        self.gamefiles_model = QtGui.QStandardItemModel()
        # Qt Delegates for QWidgets within tables
        self.ms_api_delegate = ll_models.MasterServerAPIDelegate()
        # Shared live‑query cache – one NetgameStatus per physical endpoint.
        self.netgame_cache = NetgameCache()

        self.config_paths = ll_config.ConfigPaths.discover()
        self.config = ll_config.GeneralConfig(self.config_paths)
        self.profiles = ll_config.ProfileConfig(self.config_paths)
        self.global_settings = self.config.default_settings()
        self.current_profile_settings = None

        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)

        self.app = app
        self.setWindowTitle("LiquidLauncher "+versionString)


        # Connect models
        self.ui.BrowseNetgameTable.setModel(self.current_netgame_table_model)
        self.ui.SavedNetgameTable.setModel(self.netgame_bookmark_model)
        self.ui.MasterServersTable.setModel(self.ms_model)
        self.ui.BrowseMSCombobox.setModel(self.ms_model)
        self.ui.RSSFeedCombobox.setModel(self.rss_model)
        self.ui.RSSFeedList.setModel(self.rss_model)
        self.ui.GameFilesList.setModel(self.gamefiles_model)

        # Connect delegates
        self.ui.MasterServersTable.setItemDelegateForColumn(2, self.ms_api_delegate)

        # Netgame tables sort interactively; ping ascending is the default.
        for netgame_table in (self.ui.BrowseNetgameTable, self.ui.SavedNetgameTable):
            netgame_table.setSortingEnabled(True)
            netgame_table.sortByColumn(
                ll_models.NetgameTableModel.headers.index("Ping"),
                QtCore.Qt.SortOrder.AscendingOrder,
            )

        # server ips stored internally so u don't dox people's ips if you're streaming or smth
        self.saved_server_ips = []

        # Dict associate master server widget items with server data
        self.master_server_list = []
        self.ms_list = {}

        # RSS Article cache
        self.news = {}

        # Dict associating mod list widget items with mods:
        self.mods_list = {}
        

        """
        # Download mod multithreading
        self.mod_download_qthread = ModDownloader()
        self.mod_download_qthread.start()
        self.download_mod_url_sig.connect(self.mod_download_qthread.on_download_button)
        self.download_mod_path_sig.connect(self.mod_download_qthread.on_filepath_emit)
        self.mod_download_qthread.mod_filepath_sig1.connect(self.add_mod_to_files)

        # Liquid stuff multithreading
        self.query_liquid_qthread = QueryLiquid()
        self.query_liquid_qthread.start()
        self.load_rss_sig.connect(self.query_liquid_qthread.on_load_rss)
        self.query_liquid_qthread.update_snitchmsg_sig.connect(self.ui.SnitchmsgLabel.setText)

        # Emits mod download filepath
        download_mod_path_sig = Signal(str)
        
        # Master Server Multithreading
        self.ms_qthread = QueryMasterServer(self)
        self.ms_qthread.start()
        self.query_ms_sig.connect(self.ms_qthread.on_refresh)
        self.query_ms_rooms_sig.connect(self.ms_qthread.on_query_ms_rooms)
        self.ms_qthread.server_list_sig1.connect(self.on_server_list)
        self.ms_qthread.server_list_sig2.connect(self.ms_status_cb)
        self.ms_qthread.on_ms_rooms_sig.connect(self.on_ms_rooms)
        """
        
        # load servers from file ===================================================== #
        # self.loadServerList()
        self.has_loaded_servers = False

        # allow posix systems to use wine ============================================ #
        if os.name == "posix":
            self.ui.WineRadiobutton.setEnabled(True)
        if platform.system() == "Linux":
            self.ui.FlatpakRadiobutton.setEnabled(True)

        # file dialog options to keep shit consistent ================================ #
        self.FileDialogOptions = QFileDialog.Options(0)
        # self.FileDialogOptions |= QFileDialog.DontUseNativeDialog

        # set tab to game tab initially ============================================== #
        self.ui.MainTabsStackedWidget.setCurrentIndex(1)
        self.ui.GameContentStackedWidget.setCurrentIndex(0)

        # fix resolution of skin image =============================================== #
        self.ui.PlayerSkinImage.setPixmap(QtGui.QPixmap(":/assets/img/sonic.png")
                                          .scaled(135,
                                                  190,
                                                  QtCore.Qt.KeepAspectRatio,
                                                  QtCore.Qt.FastTransformation))

        # changed skin index ========================================================= #
        self.ui.PlayerSkinInput.currentIndexChanged.connect(self.change_skin_image)

        # (Dev) settings hooks ======================================================= #
        self.ui.SaveSettingsButton.clicked.connect(self.save_settings)

        # Dock "tabs" ================================================================ #
        self.ui.NewsTabButton.clicked.connect(lambda: self.change_main_tab(0))
        self.ui.SingleplayerTabButton.clicked.connect(lambda: self.change_main_tab(1))
        self.ui.MultiplayerTabButton.clicked.connect(lambda: self.change_main_tab(2))
        self.ui.HelpTabButton.clicked.connect(lambda: self.change_main_tab(3))
        self.ui.SettingsTabButton.clicked.connect(lambda: self.change_main_tab(4))

        # profile buttons ======================================================= #
        self.ui.ProfilesAddButton.clicked.connect(self.add_profile)
        self.ui.ProfilesDeleteButton.clicked.connect(self.confirm_delete_profile)
        self.ui.ProfilesRefreshButton.clicked.connect(self.refresh_profiles)
        self.ui.ProfilesSaveButton.clicked.connect(lambda: self.save_profile_file(self.ui.GameProfileComboBox.currentText()))
        #self.ui.GameProfileComboBox.currentIndexChanged.connect(self.set_current_profile)
        self.ui.GameProfileComboBox.currentTextChanged.connect(self.load_profile)

        # Launch sript export buttons ================================================ #
        self.ui.ExportServerScriptButton.clicked.connect(self.export_server_script)
        self.ui.ExportClientScriptButton.clicked.connect(self.export_client_script)

        # game settings buttons ========================================================= #
        self.ui.GameExecFilePathBrowse.clicked.connect(self.set_game_exec_path)
        self.ui.HomePathBrowse.clicked.connect(self.set_home_path)
        self.ui.WineRadiobutton.toggled.connect(self.update_binmode_in_ui)
        self.ui.FlatpakRadiobutton.toggled.connect(self.update_binmode_in_ui)
        self.ui.NativeRadiobutton.toggled.connect(self.update_binmode_in_ui)

        # files list buttons ========================================================= #
        self.ui.GameFilesClearButton.clicked.connect(self.clear_files_list)
        self.ui.GameFilesDeleteButton.clicked.connect(self.delete_selected_files)
        self.ui.GameFilesUpButton.clicked.connect(self.move_selected_files_up)
        self.ui.GameFilesDownButton.clicked.connect(self.move_selected_files_down)
        self.ui.GameFilesAddButton.clicked.connect(self.add_files)
        self.ui.GameFilesSaveButton.clicked.connect(self.save_file_list)
        self.ui.GameFilesLoadButton.clicked.connect(self.load_file_list)
        self.ui.GameFilesExecScrBrowseButton.clicked.connect(self.set_exec_file_path)

        # modding list buttons ======================================================= #
        self.ui.BrowseModsButton.clicked.connect(self.browse_mods)
        self.ui.SearchModsButton.clicked.connect(self.search_mods)
        self.ui.SearchModsInput.returnPressed.connect(self.search_mods)
        self.ui.ModsList.itemDoubleClicked.connect(self.load_mod_page)
        self.qicons = {
            "_filetypes": {
                "lua": QtGui.QIcon(":/assets/img/filetypes/lua.png"),
                "pk3": QtGui.QIcon(":/assets/img/filetypes/pk3.png"),
                "soc": QtGui.QIcon(":/assets/img/filetypes/soc.png"),
                "wad": QtGui.QIcon(":/assets/img/filetypes/wad.png"),
                "kart": QtGui.QIcon(":/assets/img/filetypes/kart.png"),
            },
            "_teams": {
                "red": QtGui.QIcon(":/assets/img/knuckles.png"),
                "blue": QtGui.QIcon(":/assets/img/sonic.png"),
            },
            "network": {
                "idle": QtGui.QIcon(":/assets/img/icons/network-idle.png"),
                "error": QtGui.QIcon(":/assets/img/icons/network-error.png"),
                "good": QtGui.QIcon(":/assets/img/icons/network-good.png"),
            },
            "abort": QtGui.QIcon(":/assets/img/icons/abort.png"),
            "about": QtGui.QIcon(":/assets/img/icons/about.png"),
            "bookmark": QtGui.QIcon(":/assets/img/icons/bookmark-new.png"),
            "copy": QtGui.QIcon(":/assets/img/icons/copy.png"),
            "document-save": QtGui.QIcon(":/assets/img/icons/document-save.png"),
            "download": QtGui.QIcon(":/assets/img/icons/download.png"),
            "gamebanana": QtGui.QIcon(":/assets/img/icons/gamebanana.png"),
            "globe": QtGui.QIcon(":/assets/img/icons/globe.png"),
            "media-playback-start": QtGui.QIcon(":/assets/img/icons/media-playback-start.png"),
            "news": QtGui.QIcon(":/assets/img/icons/news.png"),
            "settings": QtGui.QIcon(":/assets/img/icons/settings.png"),
            "server": QtGui.QIcon(":/assets/img/icons/server.png"),
            "skybase": QtGui.QIcon(":/assets/img/icons/skybase.png"),
            "srb2mb": QtGui.QIcon(":/assets/img/icons/srb2mb.png"),
            "view-refresh": QtGui.QIcon(":/assets/img/icons/view-refresh.png"),
            "wsblue": QtGui.QIcon(":/assets/img/icons/wsblue.png"),
            "wsred": QtGui.QIcon(":/assets/img/icons/wsred.png"),
        }
        
        # Mod context menu
        self.ui.ModsList.addAction(self.qicons["media-playback-start"], "Open", self.load_mod_page)
        self.ui.ModsList.addAction(self.qicons["view-refresh"], "Refresh", self.browse_mods)
        self.ui.ModsList.addAction(self.qicons["download"], "Download", lambda: self.download_mod([self.ui.ModsList.currentItem().data(3)]))
        self.ui.ModsList.addAction(self.qicons["globe"], "Open in browser", self.open_mod_page)




        # server list buttons ======================================================== #
        #self.ui.AddServerButton.clicked.connect(self.show_add_server_dialog)
        self.ui.AddServerButton.clicked.connect(self.add_new_server_to_list)
        self.ui.JoinBookmarkButton.clicked.connect(self.join_selected_netgame_bookmark)
        self.ui.DeleteServerButton.clicked.connect(self.delete_selected_server)
        self.ui.BrowseMSCombobox.currentIndexChanged.connect(self.change_current_ms)
        #self.ui.BrowseNetgameTable.itemDoubleClicked.connect(self.selected_netgame_info)
        self.ui.ModDirBrowseButton.clicked.connect(self.set_download_path)
        # Master Server list
        #self.ui.SavedNetgameTable.itemDoubleClicked.connect(self.join_selected_netgame_bookmark)
        #
        #self.ui.BrowseMSCombobox.clicked.connect(self.change_current_ms)
        #self.ui.EditServerButton.clicked.connect(self.open_server_editor)
        self.ui.JoinAddressButton.clicked.connect(self.join_from_ip)
        self.ui.RefreshButton.clicked.connect(self.query_ms)
        #self.ui.JoinMasterServerButton.clicked.connect(self.join_ms_selection)
        self.ui.SaveNetgameButton.clicked.connect(self.bookmark_selected_netgames)
        self.ui.BrowseNetgameJoinButton.clicked.connect(self.join_selected_netgame_browse)
        # Context menu action
        self.ui.BrowseNetgameTable.addAction(self.qicons["media-playback-start"], "Join netgame", self.join_selected_netgame_browse)
        self.ui.BrowseNetgameTable.addAction(self.qicons["view-refresh"], "Refresh", self.query_netgames)
        self.ui.BrowseNetgameTable.addAction(self.qicons["bookmark"], "Bookmark", self.bookmark_selected_netgames)
        self.ui.BrowseNetgameTable.addAction(self.qicons["about"], "Netgame Info", lambda: self.selected_netgame_info(self.ui.BrowseNetgameTable))
        self.ui.BrowseNetgameTable.doubleClicked.connect(lambda: self.selected_netgame_info(self.ui.BrowseNetgameTable))

        # Bookmark table actions
        self.ui.SavedNetgameTable.addAction(self.qicons["view-refresh"],
                                            "Refresh",
                                            self.refresh_selected_bookmark)
        self.ui.SavedNetgameTable.addAction(self.qicons["about"], "Netgame Info", lambda: self.selected_netgame_info(self.ui.SavedNetgameTable))
        self.ui.SavedNetgameTable.doubleClicked.connect(lambda: self.selected_netgame_info(self.ui.SavedNetgameTable))

        # Logfile viewer buttons ================================================ #
        self.ui.logfileOpenButton.clicked.connect(lambda: self.on_open_logfile(self.ui.logfileList.currentItem().text()))
        self.ui.logfileRefreshButton.clicked.connect(self.on_refresh_logfile)
        self.ui.logfileList.doubleClicked.connect(lambda: self.on_select_logfile(self.ui.logfileList.currentItem().text()))

        # RSS feed controls ======================================================== #
        self.ui.RSSRefreshButton.clicked.connect(lambda: self.load_news(str(self.ui.RSSFeedCombobox.currentText())))
        self.ui.RSSFeedCombobox.lineEdit().returnPressed.connect(lambda: self.load_news(str(self.ui.RSSFeedCombobox.currentText())))
        self.ui.RSSArticleList.itemDoubleClicked.connect(self.load_article_web)

        self.ui.RSSArticleList.addAction("Open (link)", self.load_article_web)
        self.ui.RSSArticleList.addAction("Open (text)", self.load_article_text)
        self.ui.RSSArticleList.addAction(self.qicons["globe"], "Open in Browser", self.view_article_online)
        self.ui.RSSArticleList.addAction(self.qicons["view-refresh"], "Refresh", lambda: self.load_news(str(self.ui.RSSFeedCombobox.currentText())))

        self.ui.UseragentInput.textChanged.connect(lambda x: set_http_header("User-Agent", x))

        from ll_cheats import run_cheat as run_cheat
        self.ui.CheatInput.returnPressed.connect(lambda: run_cheat(self.ui.CheatInput.text(),self.ui))

        # MS table buttons ======================================================== #
        self.ui.MSAddButton.clicked.connect(lambda: self.ms_model.appendMasterserver({"servername": "New Master Server", "url": "http://127.0.0.1/snitch", "api": "snitch"}))
        self.ui.MSRemoveButton.clicked.connect(self.remove_ms_from_list)
        self.ui.MSListSaveButton.clicked.connect(self.save_ms_list)
        self.ui.SnitchButton.clicked.connect(lambda: self.query_liquid_qthread.on_snitch(
        self.ui.SnitchsrcCombobox.currentData(), self.ui.SnitchdestCombobox.currentText()))

        # RSS buttons ======================================================== #
        self.ui.RSSAddButton.clicked.connect(lambda: self.add_rss_to_list() )
        self.ui.RSSRemoveButton.clicked.connect( self.remove_rss_from_list )

        # Host settings Checkboxes ======================================================== #
        ## MS Room querying
        self.ui.HostMSCombobox.lineEdit().returnPressed.connect(self.query_ms_rooms)
        self.ui.MSRoomqueryrefreshButton.clicked.connect(self.query_ms_rooms)
        ## Force map checkbox
        self.ui.StartmapCheckbox.stateChanged.connect(self.on_apply_checkbox)
        ## Settings sections
        self.ui.CoopSettingsCheckbox.stateChanged.connect(self.on_apply_checkbox)
        self.ui.RingslingerSettingsCheckbox.stateChanged.connect(self.on_apply_checkbox)
        self.ui.CircuitraceSettingsCheckbox.stateChanged.connect(self.on_apply_checkbox)
        self.ui.BattlemodSettingsCheckbox.stateChanged.connect(self.on_apply_checkbox)

        # play button ================================================================ #
        self.ui.GamePlayButton.clicked.connect(self.launch_game_client)
        self.ui.ServerPlayButton.clicked.connect(self.launch_game_server)
        self.ui.ServerPlayButton.addAction(self.qicons["document-save"], "Export server launch script", self.export_server_script)
        self.ui.GamePlayButton.addAction(self.qicons["document-save"], "Export client launch script", self.export_client_script)

        # Finally start the data init
        self.init_profile()

    # RSS Functions

    def rss_enable_edit(self):
        self.ui.RSSMoveupButton.setEnabled(True)
        self.ui.RSSMovedownButton.setEnabled(True)
        self.ui.RSSRemoveButton.setEnabled(True)

    def add_rss_to_list(self, url="https://example.com/feed" ):
        new_item = QtGui.QStandardItem()
        new_item.setText(url)
        new_item.setFlags(  QtCore.Qt.ItemIsSelectable | 
                            QtCore.Qt.ItemIsEditable |
                            QtCore.Qt.ItemIsDragEnabled |
                            QtCore.Qt.ItemIsEnabled
                            )
        self.rss_model.appendRow(new_item)
        
    def remove_rss_from_list(self):
        # We only enable single selection, but iterate because Qt doesn't provide the method
        for row in {x.row() for x in self.ui.RSSFeedList.selectedIndexes()}:
            self.rss_model.removeRow(row)

    # Default functions

    def open_url(self, url):
        webbrowser.open(url)

    def show_game_options_dropdown(self):
        menu = QMenu()
        menu.addAction("Save current parameters to script", self.export_script)
        menu.exec()

    def load_news(self, feed="https://liquidunderground.github.io/feed.rss"):
        # ok lets uh, get the news feed or something?
        print("load_news({})".format(feed))
        self.ui.RSSStatusLabel.setText("Querying RSS feed...")
        self.thread_pool.start(QueryRSSThread(url=feed))

    @QtCore.Slot(object)
    def news_load_finish(self, news):

        self.news = news

        self.ui.RSSArticleList.clear()
        for item in self.news:
            self.ui.RSSArticleList.addItem("{} (by {})".format(getattr(item,"title", "[UNKNOWN]"), getattr(item,"author", "[ANONYMOUS]")))
        self.ui.RSSStatusLabel.setText(f"Fetched {len(self.news)} articles")

    def load_article_text(self):
        index = self.ui.RSSArticleList.currentRow()
        if hasattr(self.news[index], "content"):
            self.ui.RSSArticleView.setHtml(self.news[index].content[0].value)
        else:
            self.ui.RSSArticleView.setHtml("<h1>{}</h1>"
                                           "<p><img src=\":/assets/img/icons/about.png\" /></p>"
                                           "<p>No content available. This "
                                           "is most likely an issue with "
                                           "your RSS/Atom feed, not with "
                                           "your Liquid Launcher</p>"
                                           "<a href={}>View online</a>"
                                           .format(self.news[index].title, self.news[index].link))

    def load_article_web(self):
        index = self.ui.RSSArticleList.currentRow()
        self.ui.RSSArticleView.setUrl(self.news[index].link)

    def view_article_online(self, index):
        idx = self.ui.RSSArticleList.currentRow()
        self.open_url(self.news[idx].link)

    def show_add_server_dialog(self):
        self.childWindow = edit_server_main.ChildWindow(self, "", "", True)
        self.childWindow.show()
        return

    def add_new_server_to_list(self): 
        print("add_new_server_to_list")
        self.add_netgame_to_bookmarks("Dummy Server", "127.0.0.1", "5029")
        return

    def change_skin_image(self):
        asset_img = ":/assets/img/sonic.png"
        self.ui.PlayerSkinInfoText.setText(char_text.sonic)
        if self.ui.PlayerSkinInput.currentIndex() == 2:
            asset_img = ":/assets/img/tails.png"
            self.ui.PlayerSkinInfoText.setText(char_text.tails)
        if self.ui.PlayerSkinInput.currentIndex() == 3:
            asset_img = ":/assets/img/knuckles.png"
            self.ui.PlayerSkinInfoText.setText(char_text.knux)
        if self.ui.PlayerSkinInput.currentIndex() == 4:
            asset_img = ":/assets/img/rosy.png"
            self.ui.PlayerSkinInfoText.setText(char_text.amy)
        if self.ui.PlayerSkinInput.currentIndex() == 5:
            asset_img = ":/assets/img/fang.png"
            self.ui.PlayerSkinInfoText.setText(char_text.fang)
        if self.ui.PlayerSkinInput.currentIndex() == 6:
            asset_img = ":/assets/img/metal.png"
            self.ui.PlayerSkinInfoText.setText(char_text.metal)

        self.ui.PlayerSkinImage.setPixmap(
            QtGui.QPixmap(asset_img).scaled(135,
                                            190,
                                            QtCore.Qt.KeepAspectRatio,
                                            QtCore.Qt.FastTransformation))
        return

    def get_client_launch_command_headless(self):
        """
        This converts all of the launcher inputs to a single-string command to 
        launch SRB2
        """
        #com = ""
        com = []
        if self.ui.FlatpakRadiobutton.isChecked() and self.ui.FlatpakRadiobutton.isEnabled(): 
            com += ["flatpak","run",self.ui.GameExecFilePathInput.text()]
        else:
            if self.ui.WineRadiobutton.isChecked() and self.ui.WineRadiobutton.isEnabled(): 
                com +=[ "wine"]
            com += [self.ui.GameExecFilePathInput.text()]

        if self.ui.HomePathInput.text() != "": 
            com += ["-home", self.ui.HomePathInput.text() ]

        if self.ui.PlayerNameInput.text() != "": com += ["+name",self.ui.PlayerNameInput.text()]
        if self.ui.PlayerColorInput.currentText():
            com += ["+color" , str(self.ui.PlayerColorInput.currentText().lower())]
        if self.ui.PlayerSkinInput.currentText():
            com += ["+skin" , str(
            self.ui.PlayerSkinInput.currentText().lower().replace(" ", ""))]

        # get all files ====================================================== #
        if self.gamefiles_model.rowCount() > 0:
            com +=[ "-file"]
            for i in range(self.gamefiles_model.rowCount()):
                com += [self.gamefiles_model.item(i).text()]

        # add a script ======================================================= #
        if self.ui.GameFilesExecScriptInput.text() != "": 
            com += ["+exec", self.ui.GameFilesExecScriptInput.text()]

        # custom parameters ================================================== #
        if self.ui.GameArgsInput.text() != "": 
            com += shlex.split(self.ui.GameArgsInput.text())

        return com

    def get_client_launch_command(self):

        com = []
        com = self.get_client_launch_command_headless()

        # game settings (from game settings tab) ============================= #
        if self.ui.GameRendererSetting.currentIndex() == 0: com += ["+renderer","1"]
        if self.ui.GameRendererSetting.currentIndex() == 1: com += ["+renderer","2"]
        if self.ui.GameFullscreenSetting.currentIndex() == 0: com += ["+fullscreen","1"]
        if self.ui.GameFullscreenSetting.currentIndex() == 1: com += ["-borderless"]
        if self.ui.GameFullscreenSetting.currentIndex() == 2: com += ["-win"]
        if self.ui.digimusicRadiobutton.isChecked(): com += ["+digimusic","On"]
        if self.ui.midimusicRadiobutton.isChecked(): com += ["+digimusic","Off"]
        if self.ui.nomusicRadiobutton.isChecked(): com += ["-nomusic"]
        if not self.ui.sfxCheckbox.isChecked(): com += ["-nosound"]
        if self.ui.GameHorizontalResolutionInput.text() != "" and self.ui.GameVerticalResolutionInput.text() != "":
            com += [" -width " , self.ui.GameHorizontalResolutionInput.text() , " -height " \
                   , self.ui.GameVerticalResolutionInput.text() ]
        print("CLIENT COMMAND: {}".format(com))
        return com

    def get_server_launch_command(self):
        """Launch server
        """
        launch_command = []
        #launch_command = self.ui.GameExecFilePathInput.text() + " -server"
        if self.ui.DedicatedServerToggle.isChecked():
            launch_command += self.get_client_launch_command_headless()
        else:
            launch_command += self.get_client_launch_command()

        launch_command += ["-server"]

        ### General settings tab ###
        if self.ui.ServerNameInput.text() != "": launch_command += ["+servername ",self.ui.ServerNameInput.text()]
        if self.ui.AdminPasswordInput.text() != "": launch_command += ["+password",self.ui.AdminPasswordInput.text()]
        if self.ui.HostMSCombobox.currentText() != "": launch_command += ["+masterserver",self.ui.HostMSCombobox.currentText()]
        # TODO: Live Master Server room queries
        if self.ui.RoomInput.currentIndex() != 0:
            launch_command += ["-id", str(self.ui.RoomInput.itemData(self.ui.RoomInput.currentIndex()))]
        if self.ui.DedicatedServerToggle.isChecked(): launch_command += ["-dedicated"]
        if self.ui.PortInput.text() != "":
            launch_command += ["-port" , self.ui.PortInput.text()]
        else:
            launch_command += ["-port","5029"]
        if self.ui.Ipv6Checkbox.isChecked(): launch_command += ["-ipv6"]
        if self.ui.UpnpCheckbox.isChecked(): launch_command += ["-upnp"]
        if self.ui.BandwidthInput.value() != 1000:
            launch_command += ["-bandwidth",str(self.ui.BandwidthInput.value())]
        if self.ui.ExtraticInput.value() != 1:
            launch_command += ["-extratic ",str(self.ui.ExtraticInput.value())]
        #### Downloading section ####
        if self.ui.UploadToggle.isChecked():
            launch_command += ["+downloading","1"]
        else:
            launch_command += ["+downloading","0"]
        launch_command += ["+downloadspeed" , str(self.ui.DownloadspeedInput.value())]
        launch_command += ["+http_source" , self.ui.HttpsourceInput.text()]
        launch_command += ["+maxsend" , str(self.ui.MaxsendInput.value())]
        #### Timeouts & Resynch section ####
        launch_command += ["+maxping" , str(self.ui.MaxpingInput.value())]
        launch_command += ["+nettimeout" , str(self.ui.NettimeoutInput.value())]
        launch_command += ["+resynchattempts" , str(self.ui.ResynchattemptsInput.value())]

        ### Game settings tab ###
        if self.ui.StartmapCheckbox.isChecked():
            launch_command += ["-warp" , str(self.ui.StartmapInput.value())]
        launch_command += ["-gametype" , str(self.ui.GametypeInput.currentIndex())]
        launch_command += ["+advancemap" , str(self.ui.AdvanceMapInput.currentIndex())]
        launch_command += ["+inttime" , str(self.ui.InttimeInput.value())]
        if self.ui.MaxPlayersInput.value() != 8:
            launch_command += ["+maxplayers" , str(self.ui.MaxPlayersInput.value())]
        if (self.ui.ForceSkinInput.currentText() != ""):
            launch_command += ["+forceskin" , self.ui.ForceSkinInput.currentText().lower().replace( " ", "")]
        # TODO: Add the rest

        ### Coop Settings Tab ###
        if self.ui.CoopSettingsCheckbox.isChecked():
            launch_command += ["+startinglives" , str(self.ui.StartinglivesInput.value())]
            launch_command += ["+playersforexit" , str(self.ui.PlayersforexitCombobox.currentIndex())]
            launch_command += ["+competitionboxes" , str(self.ui.CompetitionboxesCombobox.currentIndex())]

        ### Ringslinger Settings Tab ###
        if self.ui.RingslingerSettingsCheckbox.isChecked():
            if self.ui.PointLimitInput.value() != 0:
                launch_command += ["+pointlimit" , str(self.ui.PointLimitInput.value())]
            launch_command += ["+matchscoring" , str(self.ui.MatchscoringCombobox.currentIndex())]
            if self.ui.TimeLimitInput.text() != "":
                launch_command += ["+timelimit" , str(self.ui.TimeLimitInput.value())]
            else:
                launch_command += ["+timelimit","0"]
            launch_command += ["+overtime", "1" if self.ui.OvertimeCheckbox.isChecked() else "0"]
            launch_command += ["+respawndelay" , str(self.ui.RespawndelayInput.value())]
            launch_command += ["+specialrings", "1" if self.ui.PowerstonesCheckbox.isChecked() else "0"]
            launch_command += ["+suddendeath", "1" if self.ui.PowerstonesCheckbox.isChecked() else "0"]
            launch_command += ["+powerstones", "1" if self.ui.PowerstonesCheckbox.isChecked() else "0"]
            launch_command += ["+matchboxes" , str(self.ui.MatchboxesCombobox.currentIndex())]
            launch_command += ["+autobalance", str(self.ui.AutobalanceCheckbox.currentIndex())]
            launch_command += ["+flagtime", str(self.ui.FlagtimeInput.value())]
            launch_command += ["+friendlyfire", "1" if self.ui.FriendlyfireCheckbox.isChecked() else "0"]
            launch_command += ["+touchtag", "1" if self.ui.TouchtagCheckbox.isChecked() else "0"]
            launch_command += ["+hidetime", str(self.ui.HidetimeInput.value())]
            # TODO: Debug
           

        ### Circuit Race Settings Tab ###
        if self.ui.CircuitraceSettingsCheckbox.isChecked():
            if self.ui.NumlapsInput.value() != 0:
                launch_command += ["+numlaps" , str(self.ui.NumlapsInput.value())]
            if self.ui.CountdowntimeInput.value() != 0:
                launch_command += ["+countdowntime" , str(self.ui.CountdowntimeInput.value())]
            if self.ui.UsemaplapsCheckbox.isChecked():
                launch_command += ["+usemaplaps","1"]
            else:
                launch_command += ["+usemaplaps","0"]

        ### Battlmod Settings Tab ###
        if self.ui.BattlemodSettingsCheckbox.isChecked():
            # TODO: Debug everything
            # Battlemod Tab
            launch_command += ["+battle_coyotetime", str(self.ui.Battle_coyotetimeInput.value())]
            launch_command += ["+battle_coyotefactor", str(self.ui.Battle_coyotefactorInput.value())]
            launch_command += ["+battle_recoveryjump", "1" if self.ui.Battle_recoveryjumpCheckbox.isChecked() else "0"]
            ## Item settings
            launch_command += ["+item_rate", str(self.ui.Item_rateCombobox.currentIndex())]
            launch_command += ["+item_type", str(self.ui.Item_typeCombobox.currentIndex()-1)]
            launch_command += ["+item_global", "1" if self.ui.Item_globalCheckbox.isChecked() else "0"]
            launch_command += ["+item_local", "1" if self.ui.Item_localCheckbox.isChecked() else "0"]
            ## Battle mode settings
            launch_command += ["+survival_lives", str(self.ui.Survival_livesInput.value())]
            launch_command += ["+battle_startrings", str(self.ui.Battle_startringsInput.value())]
            launch_command += ["+survival_revenge", str(self.ui.Survival_revengeCombobox.currentIndex())]
            launch_command += ["+survival_suddendeath", "1" if self.ui.Survival_suddendeathCheckbox.isChecked() else "0"]
            ## Battle/Survival settings
            launch_command += ["+battle_collision", "1" if self.ui.Battle_collisionsCheckbox.isChecked() else "0"]
            launch_command += ["+battle_slipstreams", "1" if self.ui.Battle_slipstreamsheckbox.isChecked() else "0"]
            launch_command += ["+battle_special", "1" if self.ui.Battle_specialCheckbox.isChecked() else "0"]
            launch_command += ["+battle_shieldstock", "1" if self.ui.Battle_shieldstocksCheckbox.isChecked() else "0"]
            launch_command += ["+battle_preround", "1" if self.ui.Battle_preroundCheckbox.isChecked() else "0"]
            ## CP Ring spawns
            launch_command += ["+cp_spawninfinity", "1" if self.ui.Cp_spawninfinityInput.isChecked() else "0"]
            launch_command += ["+cp_spawnauto", "1" if self.ui.Cp_spawnautoInput.isChecked() else "0"]
            launch_command += ["+cp_spawnbounde", "1" if self.ui.Cp_spawnbounceInput.isChecked() else "0"]
            launch_command += ["+cp_spawnbomb", "1" if self.ui.Cp_spawnbombInput.isChecked() else "0"]
            launch_command += ["+cp_spawngrenade", "1" if self.ui.Cp_spawngrenadeInput.isChecked() else "0"]
            launch_command += ["+cp_spawnrail", "1" if self.ui.Cp_spawnrailInput.isChecked() else "0"]
            launch_command += ["+cp_spawnscatter", "1" if self.ui.Cp_spawnscatterInput.isChecked() else "0"]
            ## Battle CTF
            launch_command += ["+ctf_flagdrop_graceperiod", str(self.ui.Ctf_flagdrop_graceperiodInput.value())]
            launch_command += ["+ctf_flagrespawn_graceperiod", str(self.ui.Ctf_flagrespawn_graceperiodInput.value())]
            ## Battle Diamond hunt
            launch_command += ["+diamond_capture_time", str(self.ui.Diamond_capture_timeInput.value())]
            launch_command += ["+diamond_capture_bonus", str(self.ui.Diamond_capture_bonusInput.value())]
            ## Cutsom Battlemod flags ##
            if self.ui.Battle_addoptionsInput.text() != "": 
                com += shlex.split(self.ui.Battle_addoptionsInput.text())


        print("SERVER COMMAND: {}".format(launch_command))
        return launch_command

    def query_ms_rooms(self):
        print("query_ms_rooms()")
        self.ui.MSRoomqueryrefreshButton.setEnabled(False) # MutEx lock. unlock in on_query_rooms
        self.ui.RoomInput.setEnabled(False)
        url = self.ui.HostMSCombobox.currentText()
        self.query_ms_rooms_sig.emit(url)

    def on_ms_rooms(self, data={}):
        print("on_ms_rooms({})\n".format(data))
        self.ui.RoomInput.blockSignals(True) # MutEx lock
        self.ui.RoomInput.clear()
        self.ui.RoomInput.insertItem( 0, "No room/Offline")
        for roomid, roomname in data.items():
            self.ui.RoomInput.addItem("{} (ID: {})".format(roomname,roomid),roomid)
            #self.ui.RoomInput.insertItem( self.ui.RoomInput.count(), "{} ({})".format(roomname,roomid))
        self.ui.RoomInput.blockSignals(False) # MutEx unlock
        self.ui.RoomInput.setEnabled(True) # MutEx unlock. lock in query_ms_rooms
        self.ui.MSRoomqueryrefreshButton.setEnabled(True)
        return

    #### Files tab ####
    def clear_files_list(self):
        self.gamefiles_model.clear()
        return

    def delete_selected_files(self):
        for row in {x.row() for x in self.ui.GameFilesList.selectedIndexes()}:
            self.gamefiles_model.removeRow(row)

        return

    def move_selected_files_up(self):
        for row in {x.row() for x in self.ui.GameFilesList.selectedIndexes()}:
            if row == 0: return
            c_item = self.ui.GameFilesList.takeItem(row)
            self.ui.GameFilesList.insertItem(row - 1, c_item)
            c_item.setSelected(True)
        return

    def move_selected_files_down(self):
        reservedItems = []
        row = 0
        for row in {x.row() for x in self.ui.GameFilesList.selectedIndexes()}:
            cItem = self.ui.GameFilesList.takeItem(row)
            reservedItems.append(cItem)
        for item in reservedItems:
            row += 1
            self.ui.GameFilesList.insertItem(row, item)
            item.setSelected(True)
        return

    def add_file(self, f):
        new_item = QtGui.QStandardItem()
        new_item.setText(os.path.basename(str(f)))
        new_item.setFlags(  QtCore.Qt.ItemIsSelectable |
                            QtCore.Qt.ItemIsDragEnabled |
                            QtCore.Qt.ItemIsEnabled
                            )
        filetype = str(f).split(".")[-1]
        if filetype in self.qicons["_filetypes"]:
            new_item_icon = self.qicons["_filetypes"][filetype]
            new_item.setIcon(new_item_icon)
        self.gamefiles_model.appendRow(new_item)
        return

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open files to add to SRB2", "",
                                                "All compatible SRB2 files (*.pk3 *.wad *.lua *.soc)"
                                                ";;PK3 Files (*.pk3);;WAD Files (*.wad)"
                                                ";;Lua Files (*.lua);;SOC files (*.soc)",
                                                options=self.FileDialogOptions)
        if files:
            # add each file to the file list with icon =============================== #
            for f in files:
                self.add_file(f)
        return

    def save_file_list(self):
        # convert to json compatible list ============================================ #
        items = []
        for i in range(self.ui.GameFilesList.count()):
            items.append(self.ui.GameFilesList.item(i).text())

        # open a file dialog ========================================================= #
        f, _ = QFileDialog.getSaveFileName(self, "Save file list", "", "JSON files (*.json)",
                                           options=self.FileDialogOptions)
        if f:
            with open(f, 'w') as outfile:
                json.dump(items, outfile)
        return

    def load_file_list(self):
        # open file ================================================================== #
        f, _ = QFileDialog.getOpenFileName(self, "Open file list", "", "JSON files (*.json)",
                                           options=self.FileDialogOptions)
        if f:
            with open(f, 'r') as jsonFile:
                items = json.load(jsonFile)
                for item in items:
                    self.add_file(item)
        return

    #

    def set_game_exec_path(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open script to execute on launch", "",
                                           "All compatible files (*.exe *.elf);;All files (*)",
                                           options=self.FileDialogOptions)
        if (f):
            self.ui.GameExecFilePathInput.setText(f)

    def set_home_path(self):
        f = QFileDialog.getExistingDirectory(self, "Select Directory")
        if (f):
            self.ui.HomePathInput.setText(f)

    def set_exec_file_path(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open script to execute on launch", "",
                                           "All compatible files (*.txt *.cfg);;All files (*)",
                                           options=self.FileDialogOptions)
        if (f):
            self.ui.GameFilesExecScriptInput.setText(f)

    def launch_game_client(self):
        launchCommand_client = self.get_client_launch_command()
        subprocess.Popen(launchCommand_client, cwd=Path(self.ui.HomePathInput.text()))
        return

    def launch_game_server(self):
        launchCommand_server = self.get_server_launch_command()
        subprocess.Popen(launchCommand_server, cwd=Path(self.ui.HomePathInput.text()))
        return

    def change_main_tab(self, index):
        # Reset all buttons
        self.ui.NewsTabButton.setChecked(False)
        self.ui.SingleplayerTabButton.setChecked(False)
        self.ui.MultiplayerTabButton.setChecked(False)
        self.ui.HelpTabButton.setChecked(False)
        self.ui.SettingsTabButton.setChecked(False)

        # Re-check correct button
        if index == 0:
            self.ui.NewsTabButton.setChecked(True)
        if index == 1:
            self.ui.SingleplayerTabButton.setChecked(True)
        if index == 2:
            self.ui.MultiplayerTabButton.setChecked(True)
        if index == 3:
            self.ui.HelpTabButton.setChecked(True)
        if index == 4:
            self.ui.SettingsTabButton.setChecked(True)

        self.ui.MainTabsStackedWidget.setCurrentIndex(index)
        return

    # Mods browser
    
    @QtCore.Slot()
    def open_mod_page(self):
        mod = self.ui.ModsList.currentItem().data(3).get_url()
        self.open_url(mod)

    @QtCore.Slot()
    def set_download_path(self):
        f = QFileDialog.getExistingDirectory()
        if (f):
            self.ui.ModDirInput.setText(f)

    @QtCore.Slot()
    def load_mod_page(self):
        self.ui.ModStatusLabel.setText("Downloading mod description...")
        if self.mods_list:
            mod = self.ui.ModsList.currentItem().data(3).get_url()
            #print("Mod URL: {}".format(mod.url))
            #self.ui.ModBrowser.load(mod.url)
            print("Mod URL: {}".format(mod))
            self.ui.ModBrowser.load(mod)
            self.ui.ModStatusLabel.setText("Mod successfully loaded.")
        else:
            self.ui.ModStatusLabel.setText("No mods found. Did you check your sources?")

    # ======== NEW QRunnable-based mod list slots ========
    @QtCore.Slot()
    def search_mods(self):

        self.mods_list = {}
        modsources = []

        st = self.ui.SearchModsInput.text()
        p = self.ui.SearchModPageInput.value()

        # Pass website data as kwargs (global netgame list for NetgameModSource)

        ## SRB2MB - all search links are the same so we'll check for an intersection ##
        if set(["srb2mb_srb2","srb2mb_srb2_ports","srb2mb_srb2kart","srb2mb_drrr"]).intersection(set(self.global_settings["modsources"])):
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2mb_srb2) )
        
        ## SRB2WS - all search links are the same so we'll check for an intersection ##
        if set(["srb2ws_srb2","srb2ws_srb2kart","srb2ws_drrr"]).intersection(set(self.global_settings["modsources"])):
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_blue_srb2) )

        ## Other ModSources ##
        if "gamebanana" in self.global_settings["modsources"]:
            modsources.append( Modsource.GamebananaModSource(**Modsource.gamebanana) )
        if "netgame" in self.global_settings["modsources"]:

            netgame_list = []
            for ms_row in range(self.ms_model.rowCount()):
                ng_table = self.ms_model.get_NetgameTableModel(ms_row)
                for netgame_row in range(ng_table.rowCount()):
                    netgame_list = [*netgame_list, ng_table.getNetgameByRow(netgame_row)]

            print(f"NETGAME LIST: {netgame_list} ({len(netgame_list)} Netgames)")

            modsources.append( Modsource.NetgameModSource(netgames=netgame_list) )

        self.ui.ModStatusLabel.setText("Downloading mods list...")
        self.ui.ModsList.clear()
        
        for src in modsources:
            self.thread_pool.start(ModTextsearchThread(modsource=src, searchtext=st, page=p))
    
    @QtCore.Slot()
    def browse_mods(self):
        self.ui.ModStatusLabel.setText("Downloading mods list...")
        
        self.ui.ModsList.clear()
        self.mods_list = {}
        modsources = []

        cat = self.ui.ModTypeCombo.currentText()
        p = self.ui.ModPageInput.value()

        # Pass website data as kwargs (global netgame list for NetgameModSource)
        ## SRB2MB ##
        if "srb2mb_srb2" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2mb_srb2) )
        if "srb2mb_srb2_ports" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2mb_srb2_ports) )
        if "srb2mb_srb2kart" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2mb_srb2kart) )
        if "srb2mb_drrr" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2mb_drrr) )
        ## SRB2WS Blue ##
        if "srb2ws_blue_srb2" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_blue_srb2) )
        if "srb2ws_blue_srb2kart" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_blue_srb2kart) )
        if "srb2ws_blue_drrr" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_blue_srb2) )
        ## SRB2WS Red ##
        if "srb2ws_red_srb2" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_red_srb2) )
        if "srb2ws_red_srb2kart" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_red_srb2kart) )
        if "srb2ws_red_drrr" in self.global_settings["modsources"]:
            modsources.append( Modsource.XenforoModSource(**Modsource.srb2ws_red_drrr) )

        if "skybase" in self.global_settings["modsources"]:
            modsources.append( Modsource.VbulletinModSource(**Modsource.skybase) )

        for src in modsources:
            self.thread_pool.start(ModCategorybrowseThread(modsource=src, category=cat, page=p))
    
    @QtCore.Slot(object)
    def add_mods_to_list(self, mods):
        self.ui.ModStatusLabel.setText("Click on a mod to see more "
                                       "information.")
        #self.mods_list.update(mods)

        print(f"RECEIVED MODS: {mods}")

        for mod in mods:
            self.mods_list[mod] = mod
            new_item = QtWidgets.QListWidgetItem()
            new_item.setText(mod.name)
            new_item.setData(3,self.mods_list[mod])
            #new_item.setData(3,mod)
            if mod.icon in self.qicons.keys():
                qicon = self.qicons[mod.icon]
                new_item.setIcon(qicon)

            self.ui.ModsList.addItem(new_item)


    @QtCore.Slot()
    def download_mod(self, mods=[]):
        print(f"NEW download_mod({mods})")

        self.ui.ModStatusLabel.setText("Downloading mod...")

        for mod in mods:

            dest = self.ui.ModDirInput.text() if self.ui.ModDirInput.text() != "" else os.path.join(os.path.expanduser("~"), "Downloads")
            mod_url = mod.get_download_url()

            # Depending on the type of ModSource, any mod may return multiple download links.
            # In this case, prompt the user to select which and create a bulk thread
            
            # Failsafe: Grab 'em all
            to_download = mod_url

            if type(mod_url) == str:
                to_download = [mod_url]

            if type(mod_url) == list and len(mod_url) > 1: 
                to_download = [] # TODO: Some QDialog magic
                
            self.thread_pool.start( ModDownloaderThread(mods=to_download, dest=dest) )

    #======== OLD MOD LIST FUNCTIONS ===========

    def add_mod_to_files(self, filepaths_list):
        # Unable to download?
        if filepaths_list == [None]:
            self.ui.ModStatusLabel.setText("Unable to download mod (maybe check the website)")
            pass
        else:
            self.ui.ModStatusLabel.setText("Download successfully finished.")
        if self.ui.AdddownloadtolaunchmodsCheckbox.isChecked():
            for filepath in filepaths_list:
                self.add_file(filepath)

    # Master server browser

    def _valid_master_server_row(self, index):
        """Return *index* as a row if it addresses a loaded master server."""
        try:
            row = int(index)
        except (TypeError, ValueError):
            return None

        if 0 <= row < self.ms_model.rowCount():
            return row
        return None

    def _clamp_master_server_index(self, index):
        """Clamp a saved master-server index to the loaded range.

        Returns None when no master servers are available.
        """
        row_count = self.ms_model.rowCount()
        if row_count <= 0:
            return None

        try:
            row = int(index)
        except (TypeError, ValueError):
            row = 0

        return max(0, min(row, row_count - 1))

    def _clear_current_ms(self):
        self.current_ms = None
        self.current_netgame_table_model = ll_models.NetgameTableModel()
        self.ui.BrowseNetgameTable.setModel(self.current_netgame_table_model)
        self.ui.BrowseNetgameTable.sortByColumn(
            self.current_netgame_table_model.sort_column,
            self.current_netgame_table_model.sort_order,
        )

    def _apply_master_server_selection(self, row, query_if_uninitialized=True):
        """Select *row* and query it only when it has never been loaded."""
        target_model = self.ms_model.get_NetgameTableModel(row)
        self.current_netgame_table_model = target_model
        self.ui.BrowseNetgameTable.setModel(target_model)
        self.ui.BrowseNetgameTable.sortByColumn(
            target_model.sort_column,
            target_model.sort_order,
        )
        self.current_ms = self.ms_model.getMasterserverByRow(row)

        if isinstance(getattr(self, "global_settings", None), dict):
            self.global_settings["current_ms"] = row

        if query_if_uninitialized and not target_model.initialized:
            self.query_ms()

    def _restore_master_server_selection(self):
        """Restore the saved master-server index, clamped to the loaded rows."""
        combo = self.ui.BrowseMSCombobox
        saved_index = self.global_settings.get("current_ms", 0)
        row = self._clamp_master_server_index(saved_index)

        combo.blockSignals(True)
        try:
            combo.setCurrentIndex(-1 if row is None else row)
        finally:
            combo.blockSignals(False)

        if row is None:
            self._clear_current_ms()
        else:
            self._apply_master_server_selection(row)

        return row

    def change_current_ms(self, index):
        print(f"change_current_ms({index})")
        row = self._valid_master_server_row(index)
        if row is None:
            self._clear_current_ms()
            return

        self._apply_master_server_selection(row)


    def query_ms(self):
        print("query_ms")
        self.ui.MSStatusLabel.setText("Downloading netgame list...")
        if self.current_ms != None:
            target_model = self.current_netgame_table_model
            generation = target_model.begin_query()
            self.thread_pool.start(NetgameListThread(
                mserver=self.current_ms,
                target_model=target_model,
                generation=generation,
            ))
        else:
            alertArgs = {
                "type" : "warning",
                "title" : "Master Server query failed",
                "message" : f"Master Server not found. Check your Master Servers table in the settings." \
            }
            self.alert(**alertArgs)

    
    @QtCore.Slot(list)
    def netgame_update_finish(self, netgames):

        # Publish the query result to the shared cache and refresh every
        # model that references this endpoint (browse tables and bookmarks).
        for netgame in netgames:
            if not isinstance(netgame, Netgame):
                continue

            status = self.netgame_cache.get_or_create(netgame.key)
            status.serverinfo = netgame.serverinfo
            status.playerinfo = netgame.playerinfo
            status.http_source = netgame.http_source
            status.ping = getattr(netgame, "ping", None)
            status.error = None if netgame.serverinfo is not None else "Unreachable"
            status.finish_query()

            netgame._status = status
            self._apply_netgame_status(netgame.key, status)

    @QtCore.Slot(object, object, object)
    def netgame_live_finish(self, netgame, target_model, generation):
        """Admit a live query result into the table that produced the query."""
        if not isinstance(netgame, Netgame) or target_model is None:
            return

        target_model.add_live_netgame(netgame, generation)

    def on_server_list(self, server_list, target_model=None, generation=None):
        print("on_server_list")

        if target_model is None:
            target_model = self.current_netgame_table_model

        if not target_model.is_current_generation(generation):
            return

        netgames = ll_models.unique_netgames(server_list)
        show_unresponsive = self._show_unresponsive_netgames()

        # Show cached responsive endpoints immediately while their fresh
        # query runs. In debug mode every discovered endpoint is admitted.
        for netgame in netgames:
            status = self.netgame_cache.get_or_create(netgame.key)
            netgame._status = status
            if show_unresponsive or status.serverinfo is not None:
                target_model.add_live_netgame(
                    netgame,
                    generation,
                    allow_unresponsive=show_unresponsive,
                )

        # Query every unique endpoint for fresh live data.
        for netgame in netgames:
            self.thread_pool.start(NetgameThread(
                [netgame],
                target_model=target_model,
                generation=generation,
            ))

    def _show_unresponsive_netgames(self):
        settings = getattr(self, "global_settings", None) or {}
        devsettings = settings.get("devsettings") or {}
        return bool(devsettings.get("show_unresponsive_netgames", False))

    def join_selected_netgame_browse(self):
        netgame = self._selected_netgame_for_table(self.ui.BrowseNetgameTable)
        if netgame is None:
            return

        subprocess.Popen(self.get_client_launch_command() + ["-connect", netgame.url])

    def _selected_rows(self, table):
        selection = table.selectionModel()
        rows = {index.row() for index in selection.selectedIndexes()} if selection else set()
        current_row = table.currentIndex().row()
        if not rows and current_row >= 0:
            rows.add(current_row)
        return sorted(rows)

    def _selected_browse_rows(self):
        return self._selected_rows(self.ui.BrowseNetgameTable)

    def _selected_netgame_for_table(self, table):
        """Resolve the selected netgame from *table*'s current model."""
        model = table.model()
        if model is None:
            return None

        for row in self._selected_rows(table):
            netgame = model.getNetgameByRow(row)
            if netgame is not None:
                return netgame
        return None

    def _netgame_models(self):
        """All models that can hold netgames, without duplicates."""
        models = [self.current_netgame_table_model, self.netgame_bookmark_model]
        models.extend(self.ms_model.netgame_table_models)

        unique = []
        seen = set()
        for model in models:
            if id(model) in seen:
                continue
            seen.add(id(model))
            unique.append(model)
        return unique

    def _apply_netgame_status(self, key, status):
        for model in self._netgame_models():
            model.apply_status(key, status)

    def query_netgames(self, netgames=None):
        """
        Queries the given netgames, or every netgame selected in the browser.
        """
        if not isinstance(netgames, (list, tuple)):
            netgames = []
            seen = set()
            for row in self._selected_browse_rows():
                netgame = self.current_netgame_table_model.getNetgameByRow(row)
                if netgame is not None and id(netgame) not in seen:
                    seen.add(id(netgame))
                    netgames.append(netgame)

        for netgame in netgames:
            if not isinstance(netgame, Netgame):
                continue

            status = self.netgame_cache.get_or_create(netgame.key)
            if not status.try_begin_query():
                continue

            netgame._status = status
            self._apply_netgame_status(netgame.key, status)
            self.thread_pool.start(NetgameThread([netgame]))

    def selected_netgame_info(self, table):
        model = table.model()
        if model is None:
            return

        for row in self._selected_rows(table):
            netgame = model.getNetgameByRow(row)
            if netgame is None:
                continue

            ui_netgame = NetgameDialog(self)
            ui_netgame.setNetgame(netgame)
            # UPDATE: SRB2Query-based live data upon launch
            ng_thread = NetgameThread([netgame])
            self.thread_pool.start(ng_thread)
            ng_thread.signalbus.netgame_update_finish.connect(ui_netgame.refresh)
            ui_netgame.show()

        return

    def bookmark_selected_netgames(self):

        rows = self._selected_browse_rows()
        for row in rows:
            server = self.current_netgame_table_model.getNetgameByRow(row)
            if server is None:
                continue

            name = server.get("servername") or server.get("name_plain") or server.get("name") or server.url
            self.add_netgame_to_bookmarks(
                name,
                str(server.ip),
                str(server.port),
                game=server.get("game") or "SRB2",
                version=server.get("version") or "2.2.15",
                persist=False,
            )

        if rows:
            self.save_bookmarked_netgames()

    # Saved servers

    def save_bookmarked_netgames(self):
        serv_list = {}
        for netgame in self.netgame_bookmark_model.netgames:
            name = netgame.get("name_plain") or netgame.get("name") or netgame.url
            serv_list[str(name)] = {
                "ip": str(netgame.ip),
                "port": str(netgame.port),
                "game": netgame.get("game") or netgame.get("gametype") or "SRB2",
                "version": netgame.get("version") or "",
            }

        try:
            self.config.save_bookmarks(serv_list)
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Bookmark saving error",
                "message" : "Unable to save bookmarks.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
        return

    def load_bookmarked_netgames(self):
        try:
            serv_list = self.config.load_bookmarks()
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Bookmark loading error",
                "message" : "Unable to load bookmarks.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
            return

        loaded = False
        for name, server in serv_list.items():
            if not isinstance(server, dict) or not server.get("ip"):
                continue

            try:
                self.add_netgame_to_bookmarks(
                    server.get("name") or name,
                    server.get("ip"),
                    server.get("port", 5029),
                    game=server.get("game", "SRB2"),
                    version=server.get("version", "2.2.15"),
                    persist=False,
                )
            except (TypeError, ValueError) as error:
                print(f"Unable to load bookmark {name!r}: {error}")
                continue
            loaded = True

        if loaded:
            self.save_bookmarked_netgames()
        return

    def add_netgame_to_bookmarks(self, name, ip, port, game="SRB2", version="2.2.15", persist=True):
        name = str(name) if name is not None else f"{ip}:{port}"
        netgame = Netgame(
            ip=ip,
            port=port,
            name=name,
            name_plain=name,
            gametype=str(game),
            game=str(game),
            version=str(version),
            room="",
            origin=None,
            api="bookmark",
        )
        netgame.origin = netgame.url

        self.netgame_bookmark_model.insertNetgame(0, netgame)
        self.saved_server_ips.append(str(netgame.ip))
        self.ui.SavedNetgameTable.resizeColumnsToContents()

        if persist:
            self.save_bookmarked_netgames()
            self.ui.MSStatusLabel.setText('"{}" successfully bookmarked.'.format(name))
        return

    def open_server_editor(self):
        ip = self.saved_server_ips[self.ui.SavedNetgameTable.currentRow()]
        name = self.ui.ServerList.selectedItems()[0].text()
        self.childWindow = edit_server_main.ChildWindow(self, name, ip, False)
        self.childWindow.show()
        return

    def edit_selected_server(self, name, ip):
        self.saved_server_ips[self.ui.SavedNetgameTable.currentRow()] = ip
        # Is this even necessary if the table is editable?
        self.ui.ServerList.setItem(self.ui.ServerList.currentRow(), 0).setText(name)
        self.save_bookmarked_netgames()
        return

    def delete_selected_server(self):
        rows = sorted(
            {index.row() for index in self.ui.SavedNetgameTable.selectionModel().selectedIndexes()},
            reverse=True,
        )
        for row in rows:
            self.netgame_bookmark_model.removeRows(row, 1)

        if rows:
            self.saved_server_ips = [str(netgame.ip) for netgame in self.netgame_bookmark_model.netgames]
            self.save_bookmarked_netgames()
        return

    def join_selected_netgame_bookmark(self):
        """Join current selected server in list
        """
        netgame = self.netgame_bookmark_model.getNetgameByRow(self.ui.SavedNetgameTable.currentIndex().row())
        if netgame is None:
            return

        ipString = netgame.url
        launchopts = self.get_client_launch_command() + ["-connect", ipString]
        print(f"Joining {ipString} using {launchopts}")
        subprocess.Popen(launchopts)
        return

    def refresh_selected_bookmark(self):
        netgame = self.netgame_bookmark_model.getNetgameByRow(self.ui.SavedNetgameTable.currentIndex().row())
        if netgame is not None:
            self.query_netgames([netgame])

    def join_from_ip(self):
        """Join direct address
        """
        ipString = self.ui.JoinAddressInput.text()
        subprocess.Popen(self.get_client_launch_command() + ["-connect" , ipString])
        return


    def save_ms_list(self):
        print("save_ms_list")
        servers = self.settings_get_ms_list()
        try:
            self.config.save_master_servers(servers)
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Master Server saving error",
                "message" : "Unable to save the master server list.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
            return

        self.global_settings["masterservers"] = servers
        return

    def load_ms_list(self):
        print("load_ms_list()")

        combo = self.ui.BrowseMSCombobox
        combo.blockSignals(True)
        try:
            self.ms_model.removeRows(0,self.ms_model.rowCount())

            try:
                toml_list = self.config.load_master_servers()
            except ll_config.ConfigError as error:
                alertArgs = {
                    "type" : "warning",
                    "title" : "Master Server loading error",
                    "message" : "Unable to load the master server list.",
                    "detailedText" : str(error),
                }
                self.alert(**alertArgs)
                self._clear_current_ms()
                return

            print(f"TOML list: {toml_list}")

            self.global_settings["masterservers"] = toml_list
            for ms in toml_list:
                self.ms_model.appendMasterserver(ms)

            self.ui.MasterServersTable.resizeColumnsToContents()
        finally:
            combo.blockSignals(False)

        self._restore_master_server_selection()
        return


    def add_ms_to_list(self, name="Dummy MS", url="https://localhost/", api="snitch"): 
        print("add_ms_to_list")
        self.ms_model.insertRows( self.ms_model.rowCount() )

        twi_name = QtWidgets.QTableWidgetItem(name)
        twi_url = QtWidgets.QTableWidgetItem(url)
        # Add combobox for API selection
        twi_api = QtWidgets.QComboBox()
        
        twi_api.addItem("SRB2 MS", "v1")
        twi_api.addItem("SRB2Kart/Ring Racers MS", "kartv2")
        twi_api.addItem("LiquidMS Snitch", "snitch")
        
        twi_api.setCurrentIndex(twi_api.findData(api))

        twi_name.setTextAlignment( Qt.AlignHCenter|Qt.AlignVCenter )
        twi_url.setTextAlignment( Qt.AlignHCenter|Qt.AlignVCenter )

        #self.ms_model.setData( self.ms_model.index(self.ms_model.rowCount()-1 , 0), twi_name )
        #self.ms_model.setData( self.ms_model.index(self.ms_model.rowCount()-1 , 1), twi_url )
        
        self.ms_model.setData( self.ms_model.index(self.ms_model.rowCount()-1 , 0), name )
        self.ms_model.setData( self.ms_model.index(self.ms_model.rowCount()-1 , 1), url )
        
        # Add combobox
        self.ui.MasterServersTable.setIndexWidget( self.ms_model.index(self.ms_model.rowCount()-1 , 2), twi_api)
        
        return

    def remove_ms_from_list(self): 
        print("remove_ms_from_list")
        selected_rows = sorted({x.row() for x in self.ui.MasterServersTable.selectedIndexes()}, reverse=True)
        for row in selected_rows:
            self.ms_model.removeRow(row)
        # If the current master server was removed, clear the current model.
        if self.current_ms is not None and self.current_ms not in self.ms_model.master_servers:
            self.current_ms = None
            self.current_netgame_table_model = ll_models.NetgameTableModel()
            self.ui.BrowseNetgameTable.setModel(self.current_netgame_table_model)
            self.ui.BrowseNetgameTable.sortByColumn(
                self.current_netgame_table_model.sort_column,
                self.current_netgame_table_model.sort_order,
            )
        return

    # Settings and profiles

    def closeEvent(self, e):
        #self.save_all()
        return
    
    def save_all(self):
        self.save_settings()
        self.save_profile_file(self.global_settings["current_profile"])


    def save_settings(self):
        
        new_settings = {
            "current_profile": self.global_settings.get("current_profile") or ll_config.DEFAULT_CURRENT_PROFILE,
            "current_ms": self.global_settings.get("current_ms", 0),
            "modsources": self.settings_get_modsources(),
            "rss": self.settings_get_rss(),
            "devsettings": {
                "http_user_agent": self.ui.UseragentInput.text(),
                "verbose_serverinfo": self.ui.VerboseServerinfoCheckbox.isChecked(),
                "show_unresponsive_netgames": self.ui.ShowunresponsivenetgamesCheckbox.isChecked(),
            },
            "masterservers": self.settings_get_ms_list()
        }
        
        self.global_settings = new_settings

        try:
            self.config.save(self.global_settings)
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Settings saving error",
                "message" : "Unable to save settings. Check details below.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
            return

        self.load_global_settings() # Reload settings to keep consistency


    def settings_get_rss(self):

        out = []
        for i in range(self.rss_model.rowCount()):
            url = self.rss_model.item(i).text()
            out.append(url)
        
        return out

    def settings_get_ms_list(self):

        out = []
        for i in range(self.ms_model.rowCount()):
            mserv = {
                "servername" : self.ms_model.data(self.ms_model.index(i,0)),
                "url"        : self.ms_model.data(self.ms_model.index(i,1)),
                "api"        : self.ms_model.data(self.ms_model.index(i,2)),
            }
            out.append(mserv)
        
        return out

    def settings_get_modsources(self):
        print("update_modsources()")

        new_modsources = []

        ## SRB2MB ##
        if self.ui.ModsourceSrb2mbSrb2Checkbox.isChecked():
            new_modsources += ["srb2mb_srb2"]
        if self.ui.ModsourceSrb2mbSrb2PortsCheckbox.isChecked():
            new_modsources += ["srb2mb_srb2_ports"]
        if self.ui.ModsourceSrb2mbSrb2KartCheckbox.isChecked():
            new_modsources += ["srb2mb_srb2kart"]
        if self.ui.ModsourceSrb2mbDrrrCheckbox.isChecked():
            new_modsources += ["srb2mb_drrr"]
            
        ## SRB2WS Blue ##
        if self.ui.ModsourceWSBlueSrb2Checkbox.isChecked():
            new_modsources += ["srb2ws_blue_srb2"]
        if self.ui.ModsourceWSBlueSrb2KartCheckbox.isChecked():
            new_modsources += ["srb2ws_blue_srb2kart"]
        if self.ui.ModsourceWSBlueDrrrCheckbox.isChecked():
            new_modsources += ["srb2ws_blue_drrr"]
            
        ## SRB2WS Red ##
        if self.ui.ModsourceWSRedSrb2Checkbox.isChecked():
            new_modsources += ["srb2ws_red_srb2"]
        if self.ui.ModsourceWSRedSrb2KartCheckbox.isChecked():
            new_modsources += ["srb2ws_red_srb2kart"]
        if self.ui.ModsourceWSRedDrrrCheckbox.isChecked():
            new_modsources += ["srb2ws_red_drrr"]

        ## Other ##
        if self.ui.ModsourceSkybaseCheckbox.isChecked():
            new_modsources += ["skybase"]
        if self.ui.ModsourceGamebananaCheckbox.isChecked():
            new_modsources += ["gamebanana"]
        if self.ui.ModsourceGameserverCheckbox.isChecked():
            new_modsources += ["netgame"]

        return new_modsources


    def init_profile(self):
        """Initialize selected/default profile after window has started
        """
        try:
            self.config.ensure_defaults()
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Settings initialization error",
                "message" : "Unable to initialize settings. Check details below.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)

        self.create_default_profile()

        self.refresh_profiles()
        self.load_global_settings()
        self.thread_pool.start(CheckLauncherversionThread(current_version=versionString))
        self.ui.RSSRefreshButton.clicked.emit() # "Virtual click" to fetch news

        self.load_ms_list() # Load MSes to be used
        self.load_bookmarked_netgames() # Load Bookmarks
        self.load_profile(self.global_settings["current_profile"])

        return

    def set_current_profile(self, profile):
        # Stub check but might be handy
        iprofile = profile
        if isinstance(profile, int):
            iprofile = self.ui.GameProfileComboBox.itemText(profile)

        print("set_current_profile({})".format(iprofile))

        # Mutex lock for auto-updates
        self.ui.GameProfileComboBox.blockSignals(True)
        self.ui.GameProfileComboBox.setCurrentText(iprofile)
        self.ui.GameProfileComboBox.blockSignals(False)
    
    def add_profile(self):
        filename, res = QInputDialog.getText(self, 'Create new profile', 'Filename:')
        if res and filename:
            if not filename.endswith(".toml"):
                filename = filename+".toml"
            self.save_profile_file(filename)
            self.refresh_profiles(filename)
        alertArgs = {
            "type" : "info",
            "title" : "Profile Added",
            "message" : f"Profile {filename} successfully added" \
        }
        self.alert(**alertArgs)

    def confirm_delete_profile(self):
        profile_name = self.ui.GameProfileComboBox.currentText()
        if not profile_name:
            return

        profilepath = self.profiles.path_for(profile_name)
        msg = QMessageBox()
        msg.setIcon(QMessageBox.Warning)
        msg.setText("Do you really wanna delete {}? This cannot be undone.".format(profilepath) )
        msg.setWindowTitle("Delete profile?")
        msg.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        res = msg.exec()
        if res == QMessageBox.Yes:
            self.profiles.delete(profile_name)
            self.refresh_profiles(-1) # Select the first one

    def refresh_profiles(self, newprof = None):
        try:
            profiles = self.profiles.list_profiles()
        except ll_config.ConfigError as error:
            profiles = []
            alertArgs = {
                "type" : "warning",
                "title" : "Profile listing error",
                "message" : "Unable to list profiles.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)

        self.ui.GameProfileComboBox.blockSignals(True)
        self.ui.GameProfileComboBox.clear()
        self.ui.GameProfileComboBox.addItems(profiles)
        self.ui.ProfilesDeleteButton.setEnabled(True)
        self.ui.GameProfileComboBox.blockSignals(False)
        alertArgs = {
            "type" : "info",
            "title" : "Refreshed profiles",
            "message" : f"Profile list updated" \
        }
        self.alert(**alertArgs)

    def load_global_settings(self):
        print("load_global_settings()")

        try:
            self.global_settings = self.config.load()
        except ll_config.ConfigError as error:
            self.global_settings = self.config.default_settings()
            alertArgs = {
                "type" : "warning",
                "title" : "Settings loading error",
                "message" : "Unable to load settings. Using defaults.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)

        self.apply_global_settings_to_gui()

        current_profile_file = self.global_settings.get("current_profile") or ll_config.DEFAULT_CURRENT_PROFILE
        try:
            self.current_profile_settings = self.profiles.load(current_profile_file)
        except ll_config.ConfigError as error:
            self.current_profile_settings = None
            alertArgs = {
                "type" : "warning",
                "title" : "Profile loading error",
                "message" : "Unable to load the current profile.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)

    def apply_global_settings_to_gui(self):
        self.ui.UseragentInput.setText(self.global_settings["devsettings"]["http_user_agent"])
        self.ui.VerboseServerinfoCheckbox.setChecked( self.global_settings["devsettings"]["verbose_serverinfo"])
        self.ui.ShowunresponsivenetgamesCheckbox.setChecked(
            self.global_settings["devsettings"].get("show_unresponsive_netgames", False)
        )

        self.rss_model.clear()
        if self.global_settings["rss"] != None:
            for feed in self.global_settings["rss"]:
                self.add_rss_to_list(feed)

    # === Default settings ===

    def create_default_profile(self):
        profile_name = self.global_settings.get("current_profile") or ll_config.DEFAULT_CURRENT_PROFILE
        if not self.profiles.exists(profile_name):
            print("No default profile. Creating default...")
            self.profiles.save(profile_name, self.generate_profile_dict())

    # === Loaders ===

    def load_profile(self, profile):
        print("Profile changed: {} -> {}".format(
            self.global_settings["current_profile"],
            profile
            ))
        try:
            profile_settings = self.profiles.load(profile)
        except ll_config.ConfigError as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Profile loading error",
                "message" : f"Unable to load profile {profile}.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
            return

        if profile_settings is None:
            alertArgs = {
                "type" : "warning",
                "title" : "Profile not found",
                "message" : f"Profile {profile} does not exist.",
            }
            self.alert(**alertArgs)
            return

        self.global_settings["current_profile"] = profile
        self.current_profile_settings = profile_settings
        print("Current profile settings: {}".format(self.current_profile_settings))
        self.apply_profile_settings_to_gui(self.current_profile_settings)
        alertArgs = {
            "type" : "info",
            "title" : "Profile Loaded",
            "message" : f"You are now using {profile}" \
        }
        self.alert(**alertArgs)

    def apply_profile_settings_to_gui(self, profile_settings_dict):
        """Takes profile settings dictionary and applies to the GUI state

        Args:
            profile_settings_dict (dict): A dictionary created from a
            profile TOML file
        """
        # Load modsources from global_settings
        self.ui.ModsourceGameserverCheckbox.setChecked( "netgame" in self.global_settings["modsources"] )
        self.ui.ModsourceSrb2mbSrb2Checkbox.setChecked( "srb2mb_srb2" in self.global_settings["modsources"] )
        self.ui.ModsourceSrb2mbSrb2PortsCheckbox.setChecked( "srb2mb_srb2_ports" in self.global_settings["modsources"] )
        self.ui.ModsourceSrb2mbSrb2KartCheckbox.setChecked( "srb2mb_srb2kart" in self.global_settings["modsources"] )
        self.ui.ModsourceSrb2mbDrrrCheckbox.setChecked( "srb2mb_drrr" in self.global_settings["modsources"] )
        self.ui.ModsourceWSBlueSrb2Checkbox.setChecked( "srb2ws_blue_srb2" in self.global_settings["modsources"] )
        self.ui.ModsourceWSBlueSrb2KartCheckbox.setChecked( "srb2ws_blue_srb2kart" in self.global_settings["modsources"] )
        self.ui.ModsourceWSBlueDrrrCheckbox.setChecked( "srb2ws_blue_drrr" in self.global_settings["modsources"] )
        self.ui.ModsourceWSRedSrb2Checkbox.setChecked( "srb2ws_red_srb2" in self.global_settings["modsources"] )
        self.ui.ModsourceWSRedSrb2KartCheckbox.setChecked( "srb2ws_red_srb2kart" in self.global_settings["modsources"] )
        self.ui.ModsourceWSRedDrrrCheckbox.setChecked( "srb2ws_red_drrr" in self.global_settings["modsources"] )
        self.ui.ModsourceSkybaseCheckbox.setChecked( "skybase" in self.global_settings["modsources"] )
        self.ui.ModsourceGamebananaCheckbox.setChecked( "gamebanana" in self.global_settings["modsources"] )


        # ===== Apply profile settings ===== #
        # Headless & client settings
        self.ui.PlayerNameInput.setText( profile_settings_dict["player"]["name"] )
        self.ui.PlayerSkinInput.setCurrentText( profile_settings_dict["player"]["skin"] )
        self.ui.PlayerColorInput.setCurrentText( profile_settings_dict["player"]["color"] )
        self.ui.GameHorizontalResolutionInput.setText( profile_settings_dict["game"]["resolution"]["width"] )
        self.ui.GameVerticalResolutionInput.setText( profile_settings_dict["game"]["resolution"]["height"] )
        self.ui.GameRendererSetting.setCurrentIndex( profile_settings_dict["game"]["renderer"] )
        self.ui.GameFullscreenSetting.setCurrentIndex( profile_settings_dict["game"]["windowmode"] )
        # Music setting
        try:
            self.ui.digimusicRadiobutton.setChecked(True)
            self.ui.midimusicRadiobutton.setChecked(False)
            self.ui.nomusicRadiobutton.setChecked(False)
            if profile_settings_dict["game"]["music"] == "midi":
                self.ui.digimusicRadiobutton.setChecked(False)
                self.ui.midimusicRadiobutton.setChecked(True)
                self.ui.nomusicRadiobutton.setChecked(False)
            elif profile_settings_dict["game"]["music"] == "off":
                self.ui.digimusicRadiobutton.setChecked(False)
                self.ui.midimusicRadiobutton.setChecked(False)
                self.ui.nomusicRadiobutton.setChecked(True)
        except Exception as e:
            print("No music setting found. Defaulting to \"native\".")
            self.ui.NativeRadiobutton.setChecked(True)
            self.ui.WineRadiobutton.setChecked(False)
            self.ui.FlatpakRadiobutton.setChecked(False)
        self.ui.sfxCheckbox.setChecked( profile_settings_dict["game"]["sound"] )
        self.ui.GameExecFilePathInput.setText( profile_settings_dict["game"]["exepath"] )
        self.ui.HomePathInput.setText( profile_settings_dict["game"]["homepath"] )
        self.ui.GameArgsInput.setText( profile_settings_dict["game"]["cliargs"] )
        # Binary mode (Native | WINE | Flatpak)
        try:
            if profile_settings_dict["settings"]["binmode"] == "wine":
                self.ui.NativeRadiobutton.setChecked(False)
                self.ui.WineRadiobutton.setChecked(True)
                self.ui.FlatpakRadiobutton.setChecked(False)
            elif profile_settings_dict["settings"]["binmode"] == "flatpak":
                self.ui.NativeRadiobutton.setChecked(False)
                self.ui.WineRadiobutton.setChecked(False)
                self.ui.FlatpakRadiobutton.setChecked(True)
            else:
                self.ui.NativeRadiobutton.setChecked(True)
                self.ui.WineRadiobutton.setChecked(False)
                self.ui.FlatpakRadiobutton.setChecked(False)
        except Exception as e:
            print("No binmode setting found. Defaulting to \"native\".")
            self.ui.NativeRadiobutton.setChecked(True)
            self.ui.WineRadiobutton.setChecked(False)
            self.ui.FlatpakRadiobutton.setChecked(False)

        # Modding section & Files
        self.ui.SaveFilesToConfigToggle.setChecked(profile_settings_dict["settings"]["includefiles"])
        self.ui.ModDirInput.setText(profile_settings_dict["settings"]["moddir"])

        self.gamefiles_model.clear()
        if self.ui.SaveFilesToConfigToggle.isChecked:
            for f in profile_settings_dict["files"]:
                self.add_file(f)

        # General Tab
        self.ui.ServerNameInput.setText( profile_settings_dict["host"]["hostname"] )
        self.ui.AdminPasswordInput.setText( profile_settings_dict["host"]["password"] )
        self.ui.RoomInput.setCurrentIndex( profile_settings_dict["host"]["room"] )
        self.ui.HostMSCombobox.setCurrentText( profile_settings_dict["host"]["masterserver"] )
        self.ui.DedicatedServerToggle.setChecked( profile_settings_dict["host"]["dedicated"] )
        ## Networking section
        self.ui.PortInput.setValue( profile_settings_dict["host"]["port"] )
        self.ui.Ipv6Checkbox.setChecked( profile_settings_dict["host"]["ipv6"] )
        self.ui.BandwidthInput.setValue( profile_settings_dict["host"]["bandwidth"] )
        self.ui.ExtraticInput.setValue( profile_settings_dict["host"]["extratic"] )
        self.ui.UpnpCheckbox.setChecked( profile_settings_dict["host"]["upnp"] )
        self.ui.UploadToggle.setChecked( profile_settings_dict["host"]["downloading"] )
        self.ui.DownloadspeedInput.setValue( profile_settings_dict["host"]["downloadspeed"] )
        self.ui.HttpsourceInput.setText( profile_settings_dict["host"]["http_source"] )
        self.ui.MaxsendInput.setValue( profile_settings_dict["host"]["maxsend"] )
        self.ui.MaxpingInput.setValue( profile_settings_dict["host"]["maxping"] )
        self.ui.ResynchattemptsInput.setValue( profile_settings_dict["host"]["resynchattempts"] )
        # Game Tab
        self.ui.GametypeInput.setCurrentIndex( profile_settings_dict["host"]["gametype"] )
        self.ui.StartmapCheckbox.setChecked( profile_settings_dict["host"]["forcemap"] )
        self.ui.StartmapInput.setValue( profile_settings_dict["host"]["map"] )
        self.ui.AdvanceMapInput.setCurrentIndex( profile_settings_dict["host"]["advancemap"] )
        self.ui.InttimeInput.setValue( profile_settings_dict["host"]["inttime"] )
        self.ui.PointLimitInput.setValue( profile_settings_dict["host"]["pointlimit"] )
        self.ui.AllowexitlevelCheckbox.setChecked( profile_settings_dict["host"]["allowexitlevel"] )
        self.ui.ExitmoveCheckbox.setChecked( profile_settings_dict["host"]["exitmove"] )
        self.ui.MaxPlayersInput.setValue( profile_settings_dict["host"]["maxplayers"] )
        self.ui.JoinnextroundCheckbox.setChecked( profile_settings_dict["host"]["joinnextround"] )
        self.ui.ForceSkinInput.setCurrentText( profile_settings_dict["host"]["forceskin"] )
        self.ui.RestrictskinchangesCheckbox.setChecked( profile_settings_dict["host"]["restrictskinchanges"] )
        self.ui.TailspickupCheckbox.setChecked( profile_settings_dict["host"]["tailspickup"] )
        self.ui.RespawnitemtimeInput.setValue( profile_settings_dict["host"]["respawnitemtime"] )
        self.ui.RespawnitemCheckbox.setChecked( profile_settings_dict["host"]["respawnitem"] )
        self.ui.Tv_1upInput.setValue( profile_settings_dict["host"]["tv_1up"] )
        self.ui.Tv_invincibilityInput.setValue( profile_settings_dict["host"]["tv_invincibility"] )
        self.ui.Tv_supersneakersInput.setValue( profile_settings_dict["host"]["tv_supersneakers"] )
        self.ui.Tv_bombshieldInput.setValue( profile_settings_dict["host"]["tv_bombshield"] )
        self.ui.Tv_forceshieldInput.setValue( profile_settings_dict["host"]["tv_forceshield"] )
        self.ui.Tv_jumpshieldInput.setValue( profile_settings_dict["host"]["tv_jumpshield"] )
        self.ui.Tv_ringshieldInput.setValue( profile_settings_dict["host"]["tv_ringshield"] )
        self.ui.Tv_watershieldInput.setValue( profile_settings_dict["host"]["tv_watershield"] )
        self.ui.Tv_eggmanInput.setValue( profile_settings_dict["host"]["tv_eggman"] )
        self.ui.Tv_superringInput.setValue( profile_settings_dict["host"]["tv_superring"] )
        self.ui.Tv_teleporterInput.setValue( profile_settings_dict["host"]["tv_teleporter"] )
        self.ui.Tv_recyclerInput.setValue( profile_settings_dict["host"]["tv_recycler"] )
        self.ui.SoniccdCheckbox.setChecked( profile_settings_dict["host"]["soniccd"] )
        self.ui.KillingdeadCheckbox.setChecked( profile_settings_dict["host"]["killingdead"] )
        # Co-op Tab
        self.ui.CoopSettingsCheckbox.setChecked( profile_settings_dict["host"]["applycoop"] )
        self.ui.StartinglivesInput.setValue( profile_settings_dict["host"]["startinglives"] )
        self.ui.PlayersforexitCombobox.setCurrentIndex( profile_settings_dict["host"]["playersforexit"] )
        self.ui.CompetitionboxesCombobox.setCurrentIndex( profile_settings_dict["host"]["competitionboxes"] )
        # Ringslinger Tab
        self.ui.RingslingerSettingsCheckbox.setChecked( profile_settings_dict["host"]["applyringslinger"] )
        self.ui.PointLimitInput.setValue( profile_settings_dict["host"]["pointlimit"] )
        self.ui.MatchscoringCombobox.setCurrentIndex( profile_settings_dict["host"]["matchscoring"] )
        self.ui.TimeLimitInput.setValue( profile_settings_dict["host"]["timelimit"] )
        self.ui.OvertimeCheckbox.setChecked( profile_settings_dict["host"]["overtime"] )
        self.ui.RespawndelayInput.setValue( profile_settings_dict["host"]["respawndelay"] )
        self.ui.SuddenDeathToggle.setChecked( profile_settings_dict["host"]["suddendeath"] )
        self.ui.DisableWeaponsToggle.setChecked( profile_settings_dict["host"]["disableweaponrings"] )
        self.ui.PowerstonesCheckbox.setChecked( profile_settings_dict["host"]["powerstones"] )
        self.ui.MatchboxesCombobox.setCurrentIndex( profile_settings_dict["host"]["matchboxes"] )
        self.ui.MatchboxesCombobox.setCurrentIndex( profile_settings_dict["host"]["scrambleteams"] )
        self.ui.AutobalanceCheckbox.setCurrentIndex( profile_settings_dict["host"]["autobalance"] )
        self.ui.FlagtimeInput.setValue( profile_settings_dict["host"]["flagtime"] )
        self.ui.FriendlyfireCheckbox.setChecked( profile_settings_dict["host"]["friendlyfire"] )
        self.ui.TouchtagCheckbox.setChecked( profile_settings_dict["host"]["touchtag"] )
        self.ui.HidetimeInput.setValue( profile_settings_dict["host"]["hidetime"] )
        # Circuit Race Tab
        self.ui.CircuitraceSettingsCheckbox.setChecked( profile_settings_dict["host"]["applycircuitrace"] )
        self.ui.NumlapsInput.setValue( profile_settings_dict["host"]["numlaps"] )
        self.ui.UsemaplapsCheckbox.setChecked( profile_settings_dict["host"]["usemaplaps"] )
        self.ui.CountdowntimeInput.setValue( profile_settings_dict["host"]["countdowntime"] )
        # Battlemod Tab
        self.ui.BattlemodSettingsCheckbox.setChecked( profile_settings_dict["host"]["applybattlemod"] )
        self.ui.Battle_coyotetimeInput.setValue( profile_settings_dict["host"]["battle_coyotetime"] )
        self.ui.Battle_coyotefactorInput.setValue( profile_settings_dict["host"]["battle_coyotefactor"] )
        self.ui.Battle_recoveryjumpCheckbox.setChecked( profile_settings_dict["host"]["battle_recoveryjump"] )
        ## Item settings
        self.ui.Item_rateCombobox.setCurrentIndex( profile_settings_dict["host"]["item_rate"])
        self.ui.Item_typeCombobox.setCurrentIndex( profile_settings_dict["host"]["item_type"])
        self.ui.Item_globalCheckbox.setChecked( profile_settings_dict["host"]["item_global"])
        self.ui.Item_localCheckbox.setChecked( profile_settings_dict["host"]["item_local"])
        ## Battle mode settings
        self.ui.Survival_livesInput.setValue( profile_settings_dict["host"]["survival_lives"] )
        self.ui.Battle_startringsInput.setValue( profile_settings_dict["host"]["battle_startrings"] )
        self.ui.Survival_revengeCombobox.setCurrentIndex( profile_settings_dict["host"]["survival_revenge"] )
        self.ui.Survival_suddendeathCheckbox.setChecked( profile_settings_dict["host"]["survival_suddendeath"] )
        ## Battle/Survival settings
        self.ui.Battle_collisionsCheckbox.setChecked( profile_settings_dict["host"]["battle_collisions"] )
        self.ui.Battle_slipstreamsheckbox.setChecked( profile_settings_dict["host"]["battle_slipstream"] )
        self.ui.Battle_specialCheckbox.setChecked( profile_settings_dict["host"]["battle_special"] )
        self.ui.Battle_shieldstocksCheckbox.setChecked( profile_settings_dict["host"]["battle_shieldstocks"] )
        self.ui.Battle_preroundCheckbox.setChecked( profile_settings_dict["host"]["battle_preround"] )
        ## CP Ring spawns
        self.ui.Cp_spawninfinityInput.setChecked( profile_settings_dict["host"]["cp_spawninfinity"] )
        self.ui.Cp_spawnautoInput.setChecked( profile_settings_dict["host"]["cp_spawnauto"] )
        self.ui.Cp_spawnbounceInput.setChecked( profile_settings_dict["host"]["cp_spawnbounce"] )
        self.ui.Cp_spawnbombInput.setChecked( profile_settings_dict["host"]["cp_spawnbomb"] )
        self.ui.Cp_spawngrenadeInput.setChecked( profile_settings_dict["host"]["cp_spawngrenade"] )
        self.ui.Cp_spawnrailInput.setChecked( profile_settings_dict["host"]["cp_spawnrail"] )
        self.ui.Cp_spawnscatterInput.setChecked( profile_settings_dict["host"]["cp_spawnscatter"] )
        ## Battle CTF
        self.ui.Ctf_flagdrop_graceperiodInput.setValue( profile_settings_dict["host"]["ctf_flagdrop_graceperiod"] )
        self.ui.Ctf_flagrespawn_graceperiodInput.setValue( profile_settings_dict["host"]["ctf_flagrespawn_graceperiod"] )
        ## Battle Diamond hunt
        self.ui.Diamond_capture_timeInput.setValue( profile_settings_dict["host"]["diamond_capture_time"] )
        self.ui.Diamond_capture_bonusInput.setValue( profile_settings_dict["host"]["diamond_capture_bonus"] )
        ## Battle Misc
        self.ui.Battle_addoptionsInput.setText( profile_settings_dict["host"]["battle_addoptions"] )

        self.change_skin_image()

    
    def update_binmode_in_ui(self):
        """Updates the UI according to the selected binary type.
        Technically redundant nowadays. Maybe someday it will become useful again.
        """
        if self.ui.WineRadiobutton.isChecked():
            self.ui.GameExecFilePathInput.setEnabled(True)
            self.ui.GameExecFilePathBrowse.setEnabled(True)
        elif self.ui.FlatpakRadiobutton.isChecked():
            self.ui.GameExecFilePathInput.setEnabled(True)
            self.ui.GameExecFilePathBrowse.setEnabled(False)
        else:
            self.ui.GameExecFilePathInput.setEnabled(True)
            self.ui.GameExecFilePathBrowse.setEnabled(True)

    def on_apply_checkbox(self):
        """Enable GUI elements based on other checkboxes
        """
        ## Force map checkbox
        self.ui.StartmapInput.setEnabled(self.ui.StartmapCheckbox.isChecked())
        ## Gametype Group boxes
        self.ui.CoopSettingsGroupbox.setEnabled(self.ui.CoopSettingsCheckbox.isChecked())
        self.ui.RingslingerSettingsGroupbox.setEnabled(self.ui.RingslingerSettingsCheckbox.isChecked())
        self.ui.CircuitraceSettingsGroupbox.setEnabled(self.ui.CircuitraceSettingsCheckbox.isChecked())
        self.ui.BattlemodSettingsGroupbox.setEnabled(self.ui.BattlemodSettingsCheckbox.isChecked())

    def generate_profile_dict(self):
        """Converts GUI state to a settings dictionary
        """
        toml_settings = {
            "files": [],
            "mod_download_dest": "",
            "player": {},
            "game": {"resolution": {}},
            "host": {},
            "settings": {
                "binmode": "native",
                "includefiles": True,
                "moddir": "./ll_downloads",
            }
            }

        # Binmode settings (Native | WINE | Flatpak)
        if self.ui.WineRadiobutton.isChecked():
            toml_settings["settings"]["binmode"] = "wine"
        if self.ui.FlatpakRadiobutton.isChecked():
            toml_settings["settings"]["binmode"] = "flatpak"
        else:
            toml_settings["settings"]["binmode"] = "native"

        toml_settings["settings"]["includefiles"] = self.ui.SaveFilesToConfigToggle.isChecked()
        toml_settings["settings"]["moddir"] = self.ui.ModDirInput.text()

        for i in range(self.gamefiles_model.rowCount()):
            toml_settings["files"].append(self.gamefiles_model.item(i).text())
        
        toml_settings["player"]["name"] = self.ui.PlayerNameInput.text()
        toml_settings["player"]["skin"] = str(self.ui.PlayerSkinInput.currentText())
        toml_settings["player"]["color"] = self.ui.PlayerColorInput.currentText()
        toml_settings["game"]["resolution"]["width"] = self.ui.GameHorizontalResolutionInput.text()
        toml_settings["game"]["resolution"]["height"] = self.ui.GameVerticalResolutionInput.text()
        toml_settings["game"]["renderer"] = self.ui.GameRendererSetting.currentIndex()
        toml_settings["game"]["windowmode"] = self.ui.GameFullscreenSetting.currentIndex()
        # Music settings
        if self.ui.digimusicRadiobutton.isChecked():
            toml_settings["game"]["music"] = "digital"
        elif self.ui.midimusicRadiobutton.isChecked():
            toml_settings["game"]["music"] = "midi"
        else:
            toml_settings["game"]["music"] = "off"

        toml_settings["game"]["sound"] = self.ui.sfxCheckbox.isChecked()
        toml_settings["game"]["exepath"] = self.ui.GameExecFilePathInput.text()
        toml_settings["game"]["homepath"] = self.ui.HomePathInput.text()
        toml_settings["game"]["cliargs"] = self.ui.GameArgsInput.text()

        # General Tab
        toml_settings["host"]["hostname"] = self.ui.ServerNameInput.text()
        toml_settings["host"]["password"] = self.ui.AdminPasswordInput.text()
        toml_settings["host"]["room"] = self.ui.RoomInput.currentIndex()
        toml_settings["host"]["masterserver"] = self.ui.HostMSCombobox.currentText()
        toml_settings["host"]["dedicated"] = self.ui.DedicatedServerToggle.isChecked()
        ## Networking section
        toml_settings["host"]["port"] = self.ui.PortInput.value()
        toml_settings["host"]["ipv6"] = self.ui.Ipv6Checkbox.isChecked()
        toml_settings["host"]["bandwidth"] = self.ui.BandwidthInput.value()
        toml_settings["host"]["extratic"] = self.ui.ExtraticInput.value()
        toml_settings["host"]["upnp"] = self.ui.UpnpCheckbox.isChecked()
        toml_settings["host"]["downloading"] = self.ui.UploadToggle.isChecked()
        toml_settings["host"]["downloadspeed"] = self.ui.DownloadspeedInput.value()
        toml_settings["host"]["maxsend"] = self.ui.MaxsendInput.value()
        toml_settings["host"]["maxping"] = self.ui.MaxpingInput.value()
        toml_settings["host"]["http_source"] = self.ui.HttpsourceInput.text()
        toml_settings["host"]["resynchattempts"] = self.ui.ResynchattemptsInput.value()
        # Game Tab
        toml_settings["host"]["gametype"] = self.ui.GametypeInput.currentIndex()
        toml_settings["host"]["forcemap"] = self.ui.StartmapCheckbox.isChecked()
        toml_settings["host"]["map"] = self.ui.StartmapInput.value()
        toml_settings["host"]["advancemap"] = self.ui.AdvanceMapInput.currentIndex()
        toml_settings["host"]["inttime"] = self.ui.InttimeInput.value()
        toml_settings["host"]["pointlimit"] = self.ui.PointLimitInput.value()
        toml_settings["host"]["allowexitlevel"] = self.ui.AllowexitlevelCheckbox.isChecked()
        toml_settings["host"]["exitmove"] = self.ui.ExitmoveCheckbox.isChecked()
        toml_settings["host"]["maxplayers"] = self.ui.MaxPlayersInput.value()
        toml_settings["host"]["joinnextround"] = self.ui.JoinnextroundCheckbox.isChecked()
        toml_settings["host"]["forceskin"] = str(self.ui.ForceSkinInput.currentText())
        toml_settings["host"]["restrictskinchanges"] = self.ui.RestrictskinchangesCheckbox.isChecked()
        toml_settings["host"]["tailspickup"] = self.ui.TailspickupCheckbox.isChecked()
        toml_settings["host"]["respawnitemtime"] = self.ui.RespawnitemtimeInput.value()
        toml_settings["host"]["respawnitem"] = self.ui.RespawnitemCheckbox.isChecked()
        toml_settings["host"]["tv_1up"] = self.ui.Tv_1upInput.value()
        toml_settings["host"]["tv_invincibility"] = self.ui.Tv_invincibilityInput.value()
        toml_settings["host"]["tv_supersneakers"] = self.ui.Tv_supersneakersInput.value()
        toml_settings["host"]["tv_bombshield"] = self.ui.Tv_bombshieldInput.value()
        toml_settings["host"]["tv_forceshield"] = self.ui.Tv_forceshieldInput.value()
        toml_settings["host"]["tv_jumpshield"] = self.ui.Tv_jumpshieldInput.value()
        toml_settings["host"]["tv_ringshield"] = self.ui.Tv_ringshieldInput.value()
        toml_settings["host"]["tv_watershield"] = self.ui.Tv_watershieldInput.value()
        toml_settings["host"]["tv_eggman"] = self.ui.Tv_eggmanInput.value()
        toml_settings["host"]["tv_superring"] = self.ui.Tv_superringInput.value()
        toml_settings["host"]["tv_teleporter"] = self.ui.Tv_teleporterInput.value()
        toml_settings["host"]["tv_recycler"] = self.ui.Tv_recyclerInput.value()
        toml_settings["host"]["soniccd"] = self.ui.SoniccdCheckbox.isChecked()
        toml_settings["host"]["killingdead"] = self.ui.KillingdeadCheckbox.isChecked()
        # Co-op Tab
        toml_settings["host"]["applycoop"] = self.ui.CoopSettingsCheckbox.isChecked()
        toml_settings["host"]["startinglives"] = self.ui.StartinglivesInput.value()
        toml_settings["host"]["playersforexit"] = self.ui.PlayersforexitCombobox.currentIndex()
        toml_settings["host"]["competitionboxes"] = self.ui.CompetitionboxesCombobox.currentIndex()
        # Ringslinger Tab
        toml_settings["host"]["applyringslinger"] = self.ui.RingslingerSettingsCheckbox.isChecked()
        toml_settings["host"]["pointlimit"] = self.ui.PointLimitInput.value()
        toml_settings["host"]["matchscoring"] = self.ui.MatchscoringCombobox.currentIndex()
        toml_settings["host"]["timelimit"] = self.ui.TimeLimitInput.value()
        toml_settings["host"]["overtime"] = self.ui.OvertimeCheckbox.isChecked()
        toml_settings["host"]["respawndelay"] = self.ui.RespawndelayInput.value()
        toml_settings["host"]["suddendeath"] = self.ui.SuddenDeathToggle.isChecked()
        toml_settings["host"]["disableweaponrings"] = self.ui.DisableWeaponsToggle.isChecked()
        toml_settings["host"]["powerstones"] = self.ui.PowerstonesCheckbox.isChecked()
        toml_settings["host"]["matchboxes"] = self.ui.MatchboxesCombobox.currentIndex()
        toml_settings["host"]["scrambleteams"] = self.ui.MatchboxesCombobox.currentIndex()
        toml_settings["host"]["autobalance"] = self.ui.AutobalanceCheckbox.currentIndex()
        toml_settings["host"]["flagtime"] = self.ui.FlagtimeInput.value()
        toml_settings["host"]["friendlyfire"] = self.ui.FriendlyfireCheckbox.isChecked()
        toml_settings["host"]["touchtag"] = self.ui.TouchtagCheckbox.isChecked()
        toml_settings["host"]["hidetime"] = self.ui.HidetimeInput.value()
        # Circuit Race Tab
        toml_settings["host"]["applycircuitrace"] = self.ui.CircuitraceSettingsCheckbox.isChecked()
        toml_settings["host"]["numlaps"] = self.ui.NumlapsInput.value()
        toml_settings["host"]["usemaplaps"] = self.ui.UsemaplapsCheckbox.isChecked()
        toml_settings["host"]["countdowntime"] = self.ui.CountdowntimeInput.value()
        # Battlemod Tab
        toml_settings["host"]["applybattlemod"] = self.ui.BattlemodSettingsCheckbox.isChecked()
        toml_settings["host"]["battle_coyotetime"] = self.ui.Battle_coyotetimeInput.value()
        toml_settings["host"]["battle_coyotefactor"] = self.ui.Battle_coyotefactorInput.value()
        toml_settings["host"]["battle_recoveryjump"] = self.ui.Battle_recoveryjumpCheckbox.isChecked()
        ## Item settings
        toml_settings["host"]["item_rate"] = self.ui.Item_rateCombobox.currentIndex()
        toml_settings["host"]["item_type"] = self.ui.Item_typeCombobox.currentIndex()
        toml_settings["host"]["item_global"] = self.ui.Item_globalCheckbox.isChecked()
        toml_settings["host"]["item_local"] = self.ui.Item_localCheckbox.isChecked()
        ## Battle mode settings
        toml_settings["host"]["survival_lives"] = self.ui.Survival_livesInput.value()
        toml_settings["host"]["battle_startrings"] = self.ui.Battle_startringsInput.value()
        toml_settings["host"]["survival_revenge"] = self.ui.Survival_revengeCombobox.currentIndex()
        toml_settings["host"]["survival_suddendeath"] = self.ui.Survival_suddendeathCheckbox.isChecked()
        ## Battle/Survival settings
        toml_settings["host"]["battle_collisions"] = self.ui.Battle_collisionsCheckbox.isChecked()
        toml_settings["host"]["battle_slipstream"] = self.ui.Battle_slipstreamsheckbox.isChecked()
        toml_settings["host"]["battle_special"] = self.ui.Battle_specialCheckbox.isChecked()
        toml_settings["host"]["battle_shieldstocks"] = self.ui.Battle_shieldstocksCheckbox.isChecked()
        toml_settings["host"]["battle_preround"] = self.ui.Battle_preroundCheckbox.isChecked()
        ## CP Ring spawns
        toml_settings["host"]["cp_spawninfinity"] = self.ui.Cp_spawninfinityInput.isChecked()
        toml_settings["host"]["cp_spawnauto"] = self.ui.Cp_spawnautoInput.isChecked()
        toml_settings["host"]["cp_spawnbounce"] = self.ui.Cp_spawnbounceInput.isChecked()
        toml_settings["host"]["cp_spawnbomb"] = self.ui.Cp_spawnbombInput.isChecked()
        toml_settings["host"]["cp_spawngrenade"] = self.ui.Cp_spawngrenadeInput.isChecked()
        toml_settings["host"]["cp_spawnrail"] = self.ui.Cp_spawnrailInput.isChecked()
        toml_settings["host"]["cp_spawnscatter"] = self.ui.Cp_spawnscatterInput.isChecked()
        ## Battle CTF
        toml_settings["host"]["ctf_flagdrop_graceperiod"] = self.ui.Ctf_flagdrop_graceperiodInput.value()
        toml_settings["host"]["ctf_flagrespawn_graceperiod"] = self.ui.Ctf_flagrespawn_graceperiodInput.value()
        ## Battle Diamond hunt
        toml_settings["host"]["diamond_capture_time"] = self.ui.Diamond_capture_timeInput.value()
        toml_settings["host"]["diamond_capture_bonus"] = self.ui.Diamond_capture_bonusInput.value()
        ## Battle Misc
        toml_settings["host"]["battle_addoptions"] = self.ui.Battle_addoptionsInput.text()
        return toml_settings
    
    def save_profile_file(self, filename):
        """This takes GUI state, converts to a dictionary, and saves the 
        variables to a TOML file.
        """
        print("save_profile_file({})".format(filename))

        toml_settings = self.generate_profile_dict()
        try:
            self.profiles.save(filename, toml_settings)
        except (ll_config.ConfigError, ValueError) as error:
            alertArgs = {
                "type" : "warning",
                "title" : "Profile saving error",
                "message" : f"Unable to save profile {filename}.",
                "detailedText" : str(error),
            }
            self.alert(**alertArgs)
            return

        print("Saved profile {filename}")
        alertArgs = {
            "type" : "info",
            "title" : "Profile Saved",
            "message" : f"Profile {filename} successfully saved" \
        }
        self.alert(**alertArgs)
        return

    # Misc

    def export_server_script(self):
        file_filter = "Batch files (*.bat);;Shell scripts (*.sh)"
        if (os.name == "posix"):
            file_filter = "Shell scripts (*.sh);;Batch files (*.bat)"
        file_filter += ";;All files (*)"
        fileName, _ = QFileDialog.getSaveFileName(self, "Save script", os.getcwd(), file_filter)
        if fileName:
            out_text = ""
            if fileName.endswith(".sh"): out_text += "#!bin/bash\n"
            cmd = [ i if " " not in i else "\"{}\"".format(i) for i in self.get_server_launch_command()]
            out_text += ' '.join(cmd)
            with open(fileName, "w") as f:
                f.write(out_text)
        return

    def export_client_script(self):
        file_filter = "Batch files (*.bat);;Shell scripts (*.sh)"
        if (os.name == "posix"):
            file_filter = "Shell scripts (*.sh);;Batch files (*.bat)"
        file_filter += ";;All files (*)"
        fileName, _ = QFileDialog.getSaveFileName(self, "Save script", os.getcwd(), file_filter)
        if fileName:
            out_text = ""
            if fileName.endswith(".sh"): out_text += "#!bin/bash\n"
            cmd = [ i if " " not in i else "\"{}\"".format(i) for i in self.get_client_launch_command()]
            out_text += ' '.join(cmd)
            with open(fileName, "w") as f:
                f.write(out_text)
        return


    def on_refresh_logfile(self):
        self.ui.logfileList.clear()
        f = []
        for (dirpath, dirnames, filenames) in os.walk(self.ui.HomePathInput.text() + '/logs'):
            f.extend(filenames)
        for log in sorted(f, reverse=True):
            self.ui.logfileList.addItem(log)

        self.ui.logfileListLabel.setText(f"{len(f)} log files")
        return f

    def on_open_logfile(self, logfile):
        filepath = f"{self.ui.HomePathInput.text()}/logs/{logfile}"
        if platform.system() == 'Darwin': # Mac
            subprocess.call(('open', filepath))
        elif platform.system() == 'Windows': # Windows
            os.startfile(filepath)
        else: # Linux
            subprocess.call(('xdg-open', filepath))

    def on_select_logfile(self, logfile):
        with open(f"{self.ui.HomePathInput.text()}/logs/{logfile}") as lf:
            self.ui.logfileTextarea.setPlainText( lf.read() )
        return

    def ms_status_cb(self, arg_o):
        if "type" in arg_o:
            match arg_o["type"]:
                case "info":
                    self.ui.MSStatusLabel.setText(arg_o["message"])
                case _:
                    self.alert(**arg_o)

    def alert(self, **kwargs):
        msg = QMessageBox()
        if "type" in kwargs:
            match kwargs["type"]:
                case "question":
                    msg.setIcon(QMessageBox.Question)
                case "info":
                    msg.setIcon(QMessageBox.Information)
                case "warning":
                    msg.setIcon(QMessageBox.Warning)
                case "critical":
                    msg.setIcon(QMessageBox.Critical)

        if "message" in kwargs:
            msg.setText(kwargs["message"])
        if "title" in kwargs:
            msg.setWindowTitle(kwargs["title"])
        if "detailedText" in kwargs:
            msg.setDetailedText(kwargs["detailedText"])

        msg.setStandardButtons(QMessageBox.Ok)
        msg.exec()


def main():
    app = QApplication(sys.argv)

    # 1. Works on KDE
    # 2. Looks okay on Windows 10
    # 3. Supports dark mode on Windows
    app.setStyle('fusion')
    
    w = MainWindow(app)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
