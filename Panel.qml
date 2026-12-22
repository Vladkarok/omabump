pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import Quickshell.Io
import qs.Commons
import qs.Ui
import "Model.js" as Model
// This directory's types by name, here and in every part: an unqualified
// one would give way to a type of the same name qs.Ui or qs.Commons may
// add later (an explicit import outranks the file's own directory).
import "." as Omabump

// The widget: the bar icon, and the panel it opens. This file holds the
// panel's state (the cursor, the settings view, the notes the last keys
// left) and what the keys and buttons do; its parts draw it:
// PanelHeader, AppList (its rows are AppRow, each with its RowCard and
// RowVersions), SettingsView and PanelFooter, all worded and coloured by
// one PanelLook.
Panel {
  id: root
  moduleName: "io.github.vladkarok.omabump"
  ipcTarget: "io.github.vladkarok.omabump"
  manageIpc: false

  // The bar icon's colour by Model.barIconLevel (uses the raw theme role so
  // the bar icon matches other bar widgets rather than the popup surface).
  readonly property string iconLevel: Model.barIconLevel(checker.summary)
  readonly property color iconColor: iconLevel === "warning" ? root.look.barWarning : root.look.barUrgent
  // The theme's colours, the font, the marks and the words every part of
  // the panel takes.
  readonly property Omabump.PanelLook look: Omabump.PanelLook {
    bar: root.bar
    tr: root.tr
    rightToLeft: translator.i18nValue("rightToLeft", false)
  }

  // The bar's plugin facade (PluginBarApi) as var: Panel types bar as a
  // bare QtObject, which has none of its members.
  readonly property var barApi: root.bar
  readonly property var shellApi: barApi ? barApi.shell : null

  // What all the text below is worded with, in the language Omarchy is set
  // to (Translator.qml): every binding that words text passes it to
  // Model.js, or calls look.t(), and so words it again when the language
  // changes.
  readonly property var tr: translator.tr
  // i18n/en.json, for a shell without Omarchy's Commons.Translations.
  property string englishCatalog: ""

  // The rows, each the view the checker wrote of it (Model.parseStatus).
  readonly property var apps: checker.apps
  // Desktop apps, the CLI tools, then Omabump's own row while it has
  // something to say (Model.panelLayout): the keyboard cursor walks
  // orderedApps across the sections.
  readonly property var layout: Model.panelLayout(apps)
  readonly property var orderedApps: layout.rows
  // The row Repeaters build rows only while the panel shows, its fade-out
  // included. A check replaces apps once per row it writes and each time
  // every row is rebuilt, tooltips and all; otherwise that happened in
  // every monitor's closed panel too.
  readonly property bool rowsShown: root.opened || panel.visible
  readonly property bool iconOnlyWithUpdates: Model.boolSetting(root.settings, "barIconOnlyWithUpdates", Model.defaults.barIconOnlyWithUpdates)

  property int rowIndex: 0
  property bool cursorActive: false
  // The app under the cursor, and whether a key or the mouse put it there
  // (Model.cursorIndex): the cursor follows that app when the list changes.
  property string cursorPkg: ""
  property bool cursorMoved: false
  // A key (an arrow, j or k) moved the cursor last, not the pointer: the
  // cursor's row shows its card, as a hovered row does, since its buttons
  // have taken its second line's place.
  property bool keyCursor: false
  // Why the last Skip did nothing, or what Build now does while it is off,
  // by pkg, shown as the row's second line until the panel closes: as
  // Model.partText reads them, worded where they show.
  property var actionNotes: ({})
  // The row whose Build now was explained while the setting is off: its
  // next b turns the setting on (Model.buildStep). buildExplainedAt guards
  // against an accidental double-click silently enabling unsigned builds.
  property string buildExplained: ""
  property double buildExplainedAt: 0

  // The settings view (SettingsView) swaps in for the app list; the
  // cursor's row there is settingIndex.
  property bool settingsOpen: false
  property int settingIndex: 0

  // "checked 3 min ago" reads this instead of Date.now() so it keeps moving
  // while the panel sits open.
  property double nowMs: Date.now()
  readonly property string checkedText: Model.checkedText(tr, checker.checking, checker.checkedAt, nowMs)

  // Where the panel's card is, for the rows' cards (RowCard's frame): the
  // card's content, its outer edge (its padding and border out from the
  // content), the panel's window, which covers the screen, and what moves
  // the rows on it (their scroll, the card's origin and width). A new
  // frame places a shown card again.
  readonly property var cardFrame: ({
    item: keyCatcher, inset: panel.padding + Style.space(2), screenWidth: panel.width,
    follows: [panelFlick.contentY, panel.cardOrigin, panel.contentWidth]
  })

  function refreshNow() { checker.refresh() }

  // IPC refresh, throttled (Scheduler.js): "ok" when a check that starts
  // after the call is on its way or starts now, else "throttled".
  function ipcRefresh() { return checker.ipcRefresh() }

  // Every monitor's bar builds its own copy of this widget, each with the
  // same IPC target, and a call reaches whichever copy holds the target,
  // not the one on the focused monitor. The shell's own summon, hide and
  // toggle (what `omarchy-shell shell toggle <id>` runs) act on the open
  // copy, else the focused monitor's. A shell without them leaves this
  // copy to it, as before.
  function viaShell(method) {
    return !!shellApi && typeof shellApi[method] === "function" && shellApi[method](root.moduleName, "") === true
  }

  function ipcOpen() { if (!viaShell("summon")) root.open() }
  function ipcClose() { if (!viaShell("hide")) root.close() }
  function ipcToggle() { if (!viaShell("toggle")) root.toggle() }

  // The settings view, on the copy that opened. The bar keeps one panel
  // open at a time.
  function ipcSettings() {
    if (viaShell("summon")) {
      var copies = barApi && typeof barApi.moduleWidgets === "function" ? barApi.moduleWidgets(root.moduleName) : []
      for (var i = 0; i < copies.length; i++) {
        if (copies[i] && copies[i].opened === true && typeof copies[i].showSettings === "function") {
          copies[i].showSettings(true, false)
          return
        }
      }
    }
    root.open()
    root.showSettings(true, false)
  }

  function selectedApp() {
    return orderedApps.length > 0 ? orderedApps[Model.clamp(rowIndex, 0, orderedApps.length - 1)] : null
  }

  // An arrow, j or k: the first one only shows the cursor.
  function cursorKey(dy) {
    if (dy === 0) return
    keyCursor = true
    if (!cursorActive) {
      cursorActive = true
      ensureCursorVisible()
      return
    }
    moveCursor(dy)
  }

  function moveCursor(dy) {
    if (settingsOpen) settingIndex = Model.clamp(settingIndex + dy, 0, settingsView.layout.lastRow)
    else if (orderedApps.length > 0) {
      rowIndex = Model.clamp(rowIndex + dy, 0, orderedApps.length - 1)
      cursorMoved = true
    }
    ensureCursorVisible()
  }

  function cursorItem() {
    return settingsOpen ? settingsView.itemAt(settingIndex) : appList.rowItem(rowIndex)
  }

  // The section whose first row holds the cursor: its header comes into
  // view with that row.
  function cursorSection() {
    return settingsOpen ? null : appList.firstRowSection(rowIndex)
  }

  // Keeps the keyboard cursor on screen: on open, back from the settings
  // and on every move. Columns lay their children out once per frame, and
  // rows the panel built a moment ago (it builds them only while it shows)
  // have no place yet, so they are laid out here first, innermost first.
  // A hover moves the cursor too, but onto a row already in view.
  function ensureCursorVisible() {
    var item = cursorItem()
    if (!item || !panelFlick) return
    appList.forceLayouts()
    var columns = [settingsView, body, header, footer]
    for (var i = 0; i < columns.length; i++) columns[i].forceLayout()
    if (panelFlick.height <= 0) return
    var section = cursorSection()
    var bottom = item.mapToItem(body, 0, item.height).y
    var top = section ? section.mapToItem(body, 0, 0).y : bottom - item.height
    if (top < panelFlick.contentY) panelFlick.contentY = top
    else if (bottom > panelFlick.contentY + panelFlick.height)
      panelFlick.contentY = Math.min(bottom - panelFlick.height, Math.max(0, panelFlick.contentHeight - panelFlick.height))
  }

  function showSettings(on, withCursor) {
    settingsOpen = on
    settingIndex = 0
    if (panelFlick) panelFlick.contentY = 0
    if (on) cursorActive = withCursor
    else resetCursor()
  }

  function noteCursorPkg() {
    var app = selectedApp()
    cursorPkg = app ? app.pkg : ""
  }

  // A fresh list puts the cursor on the first row with something to do.
  function resetCursor() {
    rowIndex = Model.firstActionIndex(orderedApps, checker.mutedApps, checker.skippedVersions)
    cursorMoved = false
    keyCursor = false
    gate.reset()
    cursorActive = orderedApps.length > 0
    Qt.callLater(ensureCursorVisible)
  }

  // shell.json hot-reloads and the bar injects the new settings, so the
  // controls bind to settings and this only writes the merged entry
  // (Model.settingsEntry, which also drops skips that no longer apply).
  function setSettings(changes) {
    if (!shellApi || typeof shellApi.updateEntryInline !== "function") return
    shellApi.updateEntryInline(root.moduleName,
      Model.settingsEntry(root.moduleName, root.settings, changes, apps, checker.skippedVersions))
  }

  function setSetting(key, value) {
    var changes = {}
    changes[key] = value
    setSettings(changes)
  }

  // Mute: the row stays, its update keeps Update and Enter, but it adds no
  // badge, no count and no notification until unmuted.
  function toggleMute(app) {
    if (app) setSetting("mutedApps", Model.mutedToggled(checker.mutedApps, app))
  }

  // Skip: the row's current newest version stops signalling; a newer one
  // signals again. Update and Enter keep working.
  function toggleSkip(app) {
    var result = app ? Model.skipToggled(checker.skippedVersions, app) : null
    if (!result) return
    if (result.note) setActionNote(app.pkg, result.note)
    else setSetting("skippedVersions", result.skips)
  }

  // Clears what the quiet line lists (Model.quietCleared).
  function clearQuiet() { setSettings(Model.quietCleared(apps, checker.mutedApps, checker.skippedVersions)) }

  // The installer in a terminal, for app, with option (--switch, --build)
  // or none, and the panel closed. The launcher joins its arguments into
  // one bash -c string, so the command is quoted once for that inner shell
  // and once more for bar.run's own shell.
  function runInstaller(option, app) {
    var inner = Util.shellQuote(checker.installScript) + (option !== "" ? " " + option : "") + " " + Util.shellQuote(app.pkg)
    root.bar.run("omarchy-launch-floating-terminal-with-presentation " + Util.shellQuote(inner))
    root.close()
  }

  // Non-quiet, non-plugin rows eligible for Update all.
  readonly property var batchApps: Model.batchUpdatable(orderedApps, checker.mutedApps, checker.skippedVersions)

  function updateApp(app) {
    if (!Model.updatable(app) || !root.bar) return
    runInstaller("", app)
  }

  function updateAllApps() {
    if (checker.checking || !Model.updateAllShown(batchApps.length) || !root.bar) return
    var parts = [Util.shellQuote(checker.installScript), "--all"]
    for (var i = 0; i < batchApps.length; i++) parts.push(Util.shellQuote(batchApps[i].pkg))
    root.bar.run("omarchy-launch-floating-terminal-with-presentation " + Util.shellQuote(parts.join(" ")))
    root.close()
  }

  function rollbackApp(app) {
    if (!Model.rollbackable(app) || !root.bar) return
    runInstaller("--rollback", app)
  }

  // Installed under another package name at a version the canonical package
  // matches: replace it in a terminal, where pacman asks first.
  function switchApp(app) {
    if (!Model.switchable(app) || !root.bar) return
    runInstaller("--switch", app)
  }

  // Build now (b, or the row's button), as Model.buildPress says: in a
  // terminal while the setting is on; else first what it does, then the
  // setting turned on (after a deliberate pause).
  function buildApp(app) {
    var prev = buildExplained
    var res = Model.buildPress(app, checker.buildAhead, buildExplained, buildExplainedAt, Date.now())
    buildExplained = res.explainedPkg
    buildExplainedAt = res.explainedAt
    if (res.action === "explain") {
      if (prev !== "" && prev !== app.pkg) setActionNote(prev, null)
      setActionNote(app.pkg, Model.buildOffNote(app))
    } else if (res.action === "enable") {
      setActionNote(app.pkg, null)
      setSetting("buildAhead", true)
    } else if (res.action === "build" && root.bar) runInstaller("--build", app)
  }

  // The release notes of the row's newer version (n, or the row's button),
  // in the browser: a link Model.notesUrl checked, which the checker built
  // from apps.json and the release's tag, never from a feed's document.
  // Closes the panel once the browser has it; a link no handler took says
  // so in the row's second line instead.
  function openNotes(app) {
    var url = Model.notesUrl(app)
    if (url === "") return
    if (Qt.openUrlExternally(url)) {
      setActionNote(app.pkg, null)
      root.close()
    } else setActionNote(app.pkg, Model.notesFailedNote(app))
  }

  function setActionNote(pkg, note) {
    var notes = {}
    for (var key in actionNotes) notes[key] = actionNotes[key]
    notes[pkg] = note
    actionNotes = notes
  }

  // Enter: Update when the plugin can install the row, else nothing.
  function primaryAction(app) {
    if (Model.primaryAction(app) === "update") updateApp(app)
  }

  // A row's own action, from its key or its button.
  function rowAction(action, app) {
    if (action === "update") updateApp(app)
    else if (action === "switch") switchApp(app)
    else if (action === "build") buildApp(app)
    else if (action === "mute") toggleMute(app)
    else if (action === "skip") toggleSkip(app)
    else if (action === "notes") openNotes(app)
    else if (action === "rollback") rollbackApp(app)
  }

  // Out of the bar until there is something to install, when the settings
  // say so (Model.barIconShown).
  visible: Model.barIconShown(checker.summary, iconOnlyWithUpdates, opened)
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onOpenedChanged: if (opened) {
    actionNotes = {}
    buildExplained = ""
    buildExplainedAt = 0
    settingsOpen = false
    if (panelFlick) panelFlick.contentY = 0
    resetCursor()
    nowMs = Date.now()
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
    // What is installed may have moved since the last check (an omarchy
    // update, a wrapper's mise up): Main.qml reads it again.
    checker.panelOpened()
  }
  // The plugin loader hands the widget an empty settings object while it is
  // built; the bar later sets bar, then the entry's settings, with
  // Qt.callLater. The first settings to arrive with a bar are the real ones.
  onSettingsChanged: if (root.bar) checker.settingsReady = true
  onOrderedAppsChanged: {
    var was = rowIndex
    rowIndex = Model.cursorIndex(orderedApps, cursorPkg, cursorMoved, checker.mutedApps, checker.skippedVersions)
    noteCursorPkg()
    if (rowIndex !== was && opened && !settingsOpen) Qt.callLater(ensureCursorVisible)
  }
  onRowIndexChanged: noteCursorPkg()

  // A hover moves the cursor only when the pointer moved.
  Omabump.PointerGate {
    id: gate
  }

  Omabump.Main {
    id: checker
    settings: root.settings
    tr: root.tr
  }

  Omabump.Translator {
    id: translator
    englishText: root.englishCatalog
  }

  FileView {
    path: decodeURIComponent(String(Qt.resolvedUrl("i18n/en.json")).replace(/^file:\/\//, "").replace(/[?#].*$/, ""))
    printErrors: false
    // Read before the first binding words anything: small and local.
    blockLoading: true
    // Read again when an update of Omabump replaces it, as
    // Commons.Translations reads its catalogs: the checker, already the
    // new one, words its views with the new catalog's keys.
    watchChanges: true
    onFileChanged: reload()
    onLoaded: root.englishCatalog = text()
  }

  Timer {
    interval: 30000
    running: root.opened
    repeat: true
    onTriggered: root.nowMs = Date.now()
  }

  // Quickshell's own IpcHandler rather than Omarchy's ShellIpc, which older
  // shells (r2083) lack: a missing type stops the whole file from loading.
  // qs ipc and omarchy-shell ipc both reach it; omarchy-shell just takes its
  // qs ipc fallback instead of the shell socket.
  IpcHandler {
    target: root.ipcTarget
    function open(): void { root.ipcOpen() }
    function close(): void { root.ipcClose() }
    function show(): void { root.ipcOpen() }
    function hide(): void { root.ipcClose() }
    function toggle(): void { root.ipcToggle() }
    function refresh(): string { return root.ipcRefresh() }
    function status(): string { return Model.tooltipText(root.tr, checker.summary) }
    function settings(): void { root.ipcSettings() }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.look.glyph
    active: root.iconLevel !== ""
    activeColor: root.iconColor
    tooltipText: Model.tooltipText(root.tr, checker.summary)
    onPressed: function(buttonCode) {
      if (buttonCode === Qt.MiddleButton || buttonCode === Qt.RightButton) root.refreshNow()
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(380))
    contentHeight: panel.fittedContentHeight(header.implicitHeight + body.implicitHeight + footer.implicitHeight + column.spacing * 2, Style.space(640))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      // The open dropdown list takes the keys until it closes.
      blocked: settingsView.dropdownOpen

      onMoveRequested: function(dx, dy) { root.cursorKey(dy) }
      // Return/Enter updates the selected app; Space toggles settings only so
      // a stray Space after opening the panel cannot accidentally start Update.
      onReturnRequested: {
        if (!root.cursorActive || root.settingsOpen) return
        root.cursorMoved = true
        root.primaryAction(root.selectedApp())
      }
      onActivateRequested: {
        if (!root.cursorActive || !root.settingsOpen) return
        settingsView.activate(root.settingIndex)
      }
      onCloseRequested: root.settingsOpen ? root.showSettings(false, false) : root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      // Where the pointer is over the card, header and footer included,
      // for the gate; a row's own hover comes first.
      HoverHandler {
        onPointChanged: if (hovered) gate.note(keyCatcher, point.position.x, point.position.y)
        onHoveredChanged: if (!hovered) gate.leave()
      }

      // Skip is Shift+K, and CapsLock j and k move the cursor
      // (Model.keyAction).
      onTextKey: function(t, modifiers) {
        var action = Model.keyAction(t, modifiers, root.settingsOpen, root.cursorActive)
        // A row's own action keeps the cursor on that row, though muting or
        // skipping it takes its action away (Model.cursorIndex).
        var onRow = ["switch", "mute", "skip", "build", "notes", "rollback"].indexOf(action) >= 0
        if (onRow) root.cursorMoved = true
        if (action === "down" || action === "up") root.cursorKey(action === "down" ? 1 : -1)
        else if (action === "settings") root.showSettings(!root.settingsOpen, true)
        else if (action === "back") root.showSettings(false, false)
        else if (action === "refresh") root.refreshNow()
        else if (action === "updateAll") root.updateAllApps()
        else if (onRow) root.rowAction(action, root.selectedApp())
      }

      // The hero and the footer stay put; only the rows scroll.
      Column {
        id: column
        anchors.fill: parent
        spacing: Style.space(12)

        Omabump.PanelHeader {
          id: header
          width: parent.width
          look: root.look
          meta: Model.heroMeta(root.tr, checker.summary, root.settingsOpen, root.checkedText)
          glyphColor: root.iconLevel !== "" ? root.iconColor : root.look.foreground
          settingsOpen: root.settingsOpen
          checking: checker.checking
          checkedText: root.checkedText
          note: checker.failureText !== "" ? checker.failureText : Model.partsText(root.tr, checker.pkgsNoteParts)
          updateAllCount: root.batchApps.length
          onRefreshClicked: root.refreshNow()
          onSettingsClicked: root.showSettings(!root.settingsOpen, false)
          onUpdateAllClicked: root.updateAllApps()
        }

        Flickable {
          id: panelFlick
          width: parent.width
          height: Math.max(0, column.height - header.height - footer.height - column.spacing * 2)
          contentWidth: width
          contentHeight: body.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          flickableDirection: Flickable.VerticalFlick
          interactive: contentHeight > height
          // Shown whenever the rows run past the card, so the list says it
          // scrolls before it is scrolled.
          ScrollBar.vertical: ScrollBar { id: scrollBar; policy: panelFlick.interactive ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

          Column {
            id: body
            // Rows stop short of the scroll bar so it never covers a button.
            width: panelFlick.width - (panelFlick.interactive ? scrollBar.width + Style.space(4) : 0)
            spacing: Style.space(12)

            Omabump.AppList {
              id: appList
              visible: !root.settingsOpen
              width: parent.width
              look: root.look
              layout: root.layout
              emptyText: Model.emptyText(root.tr, checker.summary, checker.hiddenCliCount)
              rowsShown: root.rowsShown
              cursorActive: root.cursorActive
              cursorIndex: root.rowIndex
              keyCursor: root.keyCursor
              settingsOpen: root.settingsOpen
              pointerGate: gate
              cardFrame: root.cardFrame
              buildAhead: checker.buildAhead
              mutedApps: checker.mutedApps
              skippedVersions: checker.skippedVersions
              actionNotes: root.actionNotes
              buildExplained: root.buildExplained
              onRowPointed: function(index) {
                root.cursorActive = true
                root.rowIndex = index
                root.cursorMoved = true
                root.keyCursor = false
              }
              onButtonHovered: root.keyCursor = false
              onActionRequested: function(action, app) { root.rowAction(action, app) }
            }

            Omabump.SettingsView {
              id: settingsView
              visible: root.settingsOpen
              width: parent.width
              look: root.look
              settings: root.settings
              apps: root.apps
              mutedApps: checker.mutedApps
              skippedVersions: checker.skippedVersions
              refreshIntervalSec: checker.refreshIntervalSec
              cursorActive: root.cursorActive
              settingIndex: root.settingIndex
              onPointed: function(index) {
                root.cursorActive = true
                root.settingIndex = index
              }
              onChangeRequested: function(key, value) { root.setSetting(key, value) }
              onClearRequested: root.clearQuiet()
              onDropdownClosed: Qt.callLater(function() { keyCatcher.forceActiveFocus() })
              // Clear, or a settings change from elsewhere, can leave the
              // quiet line empty, and then it hides: the settings cursor
              // must not stay on it. Asked afresh: the layout binding may
              // not have caught up yet.
              onQuietTextChanged: if (settingsView.quietText === "")
                root.settingIndex = Model.clamp(root.settingIndex, 0, Model.settingsLayout(settingsView.rows.length, false).lastRow)
            }
          }
        }

        Omabump.PanelFooter {
          id: footer
          width: parent.width
          look: root.look
          hint: Model.hintText(root.tr, root.settingsOpen, root.cursorActive ? root.selectedApp() : null, root.orderedApps.length,
            checker.mutedApps, checker.skippedVersions,
            root.cursorActive ? Model.buildStep(root.selectedApp(), checker.buildAhead, root.buildExplained) : "",
            root.batchApps.length)
          following: Model.followingText(root.tr, checker.summary)
        }
      }
    }
  }
}
