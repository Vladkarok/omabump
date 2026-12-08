pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Panel {
  id: root
  moduleName: "io.github.vladkarok.omabump"
  ipcTarget: "io.github.vladkarok.omabump"
  manageIpc: false

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  // A release only the vendor has: a caution short of urgent.
  // A shell before the warning role (Omarchy's Color.qml of mid-November
  // 2026 and earlier) has none, and an undefined colour paints black: its
  // own default for the role then.
  readonly property color warning: Commons.Color.warning !== undefined ? Commons.Color.warning : "#c4a35a"
  // The bar icon's colour by Model.barIconLevel.
  readonly property string iconLevel: Model.barIconLevel(checker.summary)
  readonly property color iconColor: iconLevel === "warning" ? warning : urgent
  // Part way from the foreground to the card's background, so it is dimmer
  // on light themes too (Qt.darker turns dark text darker still). Flattened
  // rather than Util.alpha(foreground, …): buttons that take dim as their
  // foreground replace its alpha. 0.6 about matches the old
  // Qt.darker(foreground, 1.55) on dark themes.
  readonly property color dim: Qt.tint(Qt.rgba(surface.r, surface.g, surface.b, 1), Util.alpha(foreground, 0.6))
  readonly property color surface: Commons.Color.popups.background
  readonly property bool lightSurface: Model.luminance(surface) >= 0.5
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property string glyph: ""
  // A row without a logo: a terminal for a CLI tool, a window for an app,
  // Omabump's own mark for its row.
  readonly property string cliMark: ""
  readonly property string appMark: "󰣆"

  // The bar's plugin facade (PluginBarApi) as var: Panel types bar as a
  // bare QtObject, which has none of its members.
  readonly property var barApi: root.bar
  readonly property var shellApi: barApi ? barApi.shell : null

  // What all the text below is worded with, in the language Omarchy is set
  // to (Translator.qml): every binding that words text passes it to
  // Model.js, or calls t(), and so words it again when the language changes.
  readonly property var tr: translator.tr
  // A catalog string, filled (Model.say).
  function t(key, args) { return Model.say(root.tr, key, args) }
  // i18n/en.json, for a shell without Omarchy's Commons.Translations.
  property string englishCatalog: ""
  // A glyph that points from the installed version to the newer one: the
  // other way round in a right-to-left language.
  readonly property bool rightToLeft: translator.i18nValue("rightToLeft", false)
  readonly property string forwardGlyph: rightToLeft ? "←" : "→"

  readonly property var apps: checker.apps
  // Desktop apps, the CLI tools, then Omabump's own row while it has
  // something to say (Model.panelLayout): the keyboard cursor walks
  // orderedApps across the sections.
  readonly property var layout: Model.panelLayout(apps)
  readonly property var desktopApps: layout.desktop
  readonly property var cliApps: layout.cli
  readonly property var pluginApps: layout.plugin
  readonly property var orderedApps: layout.rows
  // The row Repeaters build rows only while the panel shows, its fade-out
  // included. A check replaces apps once per row it writes and each time
  // every row is rebuilt, tooltips and all; otherwise that happened in
  // every monitor's closed panel too.
  readonly property bool rowsShown: root.opened || panel.visible
  readonly property int updateCount: checker.updateCount
  readonly property bool iconOnlyWithUpdates: Model.boolSetting(root.settings, "barIconOnlyWithUpdates", false)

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
  // Model.noteText reads them, worded where they show.
  property var actionNotes: ({})
  // The row whose Build now was explained while the setting is off: its
  // next b turns the setting on (Model.buildStep).
  property string buildExplained: ""

  // The settings view swaps in for the app list. Its rows are the check
  // interval dropdown, then the toggles in settingRows. The dropdown comes
  // first because the stock Dropdown always opens downward: here its list
  // falls over the toggles, inside the card, instead of past its bottom.
  property bool settingsOpen: false
  property int settingIndex: 0
  readonly property var settingRows: [
    { key: "showCli", fallback: true, label: t("settings.showCli"), description: t("settings.showCliNote") },
    { key: "barIconOnlyWithUpdates", fallback: false, label: t("settings.iconOnly"), description: t("settings.iconOnlyNote") },
    { key: "notify", fallback: true, label: t("settings.notify"), description: "" },
    { key: "buildAhead", fallback: false, label: t("settings.buildAhead"), description: t("settings.buildAheadNote") }
  ]
  readonly property string quietText: Model.quietText(tr, apps, checker.mutedApps, checker.skippedVersions)
  // Which row is which: the interval, the toggles, then the "Muted: …" line
  // with its Clear button, while it lists any (Model.settingsLayout).
  readonly property var settingsLayout: Model.settingsLayout(settingRows.length, quietText !== "")
  readonly property var intervalChoices: [300, 900, 1800, 3600, 21600, 86400]

  // "checked 3 min ago" reads this instead of Date.now() so it keeps moving
  // while the panel sits open.
  property double nowMs: Date.now()
  readonly property string checkedText: Model.checkedText(tr, checker.checking, checker.checkedAt, nowMs)

  function refreshNow() { checker.refresh() }

  // IPC refresh, throttled (Model.ipcRefreshAction): "ok" when a check that
  // starts after the call is on its way or starts now, else "throttled".
  function ipcRefresh() {
    var action = Model.ipcRefreshAction(checker.refreshPending, checker.refreshRunning, checker.checking,
      Date.now(), checker.lastCheckEndMs)
    if (action === "throttled") return "throttled"
    if (action === "refresh") checker.refresh()
    return "ok"
  }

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
    if (settingsOpen) settingIndex = Model.clamp(settingIndex + dy, 0, settingsLayout.lastRow)
    else if (orderedApps.length > 0) {
      rowIndex = Model.clamp(rowIndex + dy, 0, orderedApps.length - 1)
      cursorMoved = true
    }
    ensureCursorVisible()
  }

  function cursorItem() {
    if (settingsOpen) {
      if (settingIndex === settingsLayout.intervalRow) return intervalSurface
      if (settingIndex === settingsLayout.quietRow) return quietSurface
      return settingsRepeater.itemAt(settingIndex - settingsLayout.toggleOffset)
    }
    // Model.rowPlace names the section; each has its own Repeater.
    var place = Model.rowPlace(layout, rowIndex)
    var repeaters = { desktop: desktopRepeater, cli: cliRepeater, plugin: pluginRepeater }
    return repeaters[place.section].itemAt(place.index)
  }

  // The section whose first row holds the cursor: its header comes into
  // view with that row.
  function cursorSection() {
    if (settingsOpen) return null
    var place = Model.rowPlace(layout, rowIndex)
    var sections = { desktop: desktopSection, cli: cliSection, plugin: pluginSection }
    return place.first ? sections[place.section] : null
  }

  // Keeps the keyboard cursor on screen: on open, back from the settings
  // and on every move. Columns lay their children out once per frame, and
  // rows the panel built a moment ago (it builds them only while it shows)
  // have no place yet, so they are laid out here first, innermost first.
  // A hover moves the cursor too, but onto a row already in view.
  function ensureCursorVisible() {
    var item = cursorItem()
    if (!item || !panelFlick) return
    var columns = [desktopRows, cliRows, pluginRows, desktopSection, cliSection, pluginSection, settingsSection, body, header, footer]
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
    pointerGate.reset()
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

  function settingOn(row) { return Model.settingValue(root.settings, row.key, row.fallback) }

  function activateSetting() {
    if (settingIndex === settingsLayout.intervalRow) {
      intervalDropdown.open()
      return
    }
    // The quiet row is hidden while it has nothing to list.
    if (settingIndex === settingsLayout.quietRow) {
      if (quietText !== "") clearQuiet()
      return
    }
    var row = settingRows[settingIndex - settingsLayout.toggleOffset]
    setSetting(row.key, !settingOn(row))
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

  // The launcher joins its arguments into one bash -c string, so the command
  // is quoted once for that inner shell and once more for bar.run's own shell.
  function updateApp(app) {
    if (!Model.updatable(app) || !root.bar) return
    var inner = Util.shellQuote(checker.installScript) + " " + Util.shellQuote(app.pkg)
    root.bar.run("omarchy-launch-floating-terminal-with-presentation " + Util.shellQuote(inner))
    root.close()
  }

  // Installed under another package name at a version the canonical package
  // matches: replace it in a terminal, where pacman asks first.
  function switchApp(app) {
    if (!Model.switchable(app) || !root.bar) return
    var inner = Util.shellQuote(checker.installScript) + " --switch " + Util.shellQuote(app.pkg)
    root.bar.run("omarchy-launch-floating-terminal-with-presentation " + Util.shellQuote(inner))
    root.close()
  }

  // Build now (b, or the row's button), as Model.buildStep says: in a
  // terminal while the setting is on; else first what it does, then the
  // setting turned on.
  function buildApp(app) {
    var step = Model.buildStep(app, checker.buildAhead, buildExplained)
    if (step === "explain") {
      buildExplained = app.pkg
      setActionNote(app.pkg, Model.buildOffNote(app))
    } else if (step === "enable") {
      setActionNote(app.pkg, null)
      buildExplained = ""
      setSetting("buildAhead", true)
    } else if (step === "build" && root.bar) {
      var inner = Util.shellQuote(checker.installScript) + " --build " + Util.shellQuote(app.pkg)
      root.bar.run("omarchy-launch-floating-terminal-with-presentation " + Util.shellQuote(inner))
      root.close()
    }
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

  // The cards beside the panel (SideTip) are at most cardMaxWidth wide,
  // so their text wraps; beside a panel with less room than they want,
  // at least cardMinWidth, else they go below the row.
  readonly property real cardMaxWidth: Style.space(340)
  readonly property real cardMinWidth: Style.space(220)

  // A row's name and its second line, one above the other (AppRow).
  readonly property real twoLineHeight: Math.ceil(nameMetrics.height) + Math.ceil(lineMetrics.height) + Style.space(1)
  FontMetrics { id: nameMetrics; font.family: root.fontFamily; font.pixelSize: Style.font.body }
  FontMetrics { id: lineMetrics; font.family: root.fontFamily; font.pixelSize: Style.font.caption }

  // Where a row's card goes (Model.cardPlace), relative to the row item:
  // natural is how wide its text wants it. The panel's window covers the
  // screen, so window pixels are the screen's; the card's outer edge is
  // its padding and border out from the content (keyCatcher). follows:
  // what the place depends on beyond those (a binding passes them, so it
  // places the card again when they change); unread here.
  function cardPlace(item, natural, follows) {
    var content = keyCatcher.mapToItem(null, 0, 0)
    var at = item.mapToItem(null, 0, 0)
    var inset = panel.padding + Style.space(2)
    var place = Model.cardPlace({
      screenWidth: panel.width, margin: Style.space(6), gap: Style.space(8),
      cardLeft: content.x - inset, cardRight: content.x + keyCatcher.width + inset,
      contentLeft: content.x, contentRight: content.x + keyCatcher.width,
      rowTop: at.y, rowBottom: at.y + item.height,
      natural: natural, maxWidth: cardMaxWidth, minWidth: cardMinWidth
    })
    return { side: place.side, x: place.x - at.x, y: place.y - at.y, width: place.width }
  }

  function iconUrl(app) {
    var path = Model.iconPath(app, root.lightSurface)
    return path !== "" ? Qt.resolvedUrl(path) : ""
  }

  // Out of the bar until there is something to install, when the settings
  // say so (Model.barIconShown).
  visible: Model.barIconShown(checker.summary, iconOnlyWithUpdates, opened)
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onOpenedChanged: if (opened) {
    actionNotes = {}
    buildExplained = ""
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
  PointerGate {
    id: pointerGate
  }
  // Clear, or a settings change from elsewhere, can leave the quiet line
  // empty, and then it hides: the settings cursor must not stay on it.
  // Asked afresh: the settingsLayout binding may not have caught up yet.
  onQuietTextChanged: if (quietText === "")
    settingIndex = Model.clamp(settingIndex, 0, Model.settingsLayout(settingRows.length, false).lastRow)

  Main {
    id: checker
    settings: root.settings
    tr: root.tr
  }

  Translator {
    id: translator
    englishText: root.englishCatalog
  }

  FileView {
    path: decodeURIComponent(String(Qt.resolvedUrl("i18n/en.json")).replace(/^file:\/\//, "").replace(/[?#].*$/, ""))
    printErrors: false
    // Read before the first binding words anything: small and local.
    blockLoading: true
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
    text: root.glyph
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
      blocked: intervalDropdown.popupOpen

      onMoveRequested: function(dx, dy) { root.cursorKey(dy) }
      onActivateRequested: {
        if (!root.cursorActive) return
        if (root.settingsOpen) root.activateSetting()
        else {
          root.cursorMoved = true
          root.primaryAction(root.selectedApp())
        }
      }
      onCloseRequested: root.settingsOpen ? root.showSettings(false, false) : root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      // Where the pointer is over the card, header and footer included,
      // for pointerGate; a row's own hover comes first.
      HoverHandler {
        onPointChanged: if (hovered) pointerGate.note(keyCatcher, point.position.x, point.position.y)
        onHoveredChanged: if (!hovered) pointerGate.leave()
      }

      // Skip is Shift+K, and CapsLock j and k move the cursor
      // (Model.keyAction).
      onTextKey: function(t, modifiers) {
        var action = Model.keyAction(t, modifiers, root.settingsOpen, root.cursorActive)
        // A row's own action keeps the cursor on that row, though muting or
        // skipping it takes its action away (Model.cursorIndex).
        if (["switch", "mute", "skip", "build", "notes"].indexOf(action) >= 0) root.cursorMoved = true
        if (action === "down" || action === "up") root.cursorKey(action === "down" ? 1 : -1)
        else if (action === "settings") root.showSettings(!root.settingsOpen, true)
        else if (action === "back") root.showSettings(false, false)
        else if (action === "refresh") root.refreshNow()
        else if (action === "switch") root.switchApp(root.selectedApp())
        else if (action === "build") root.buildApp(root.selectedApp())
        else if (action === "mute") root.toggleMute(root.selectedApp())
        else if (action === "skip") root.toggleSkip(root.selectedApp())
        else if (action === "notes") root.openNotes(root.selectedApp())
      }

      // The hero and the footer stay put; only the rows scroll.
      Column {
        id: column
        anchors.fill: parent
        spacing: Style.space(12)

        Column {
          id: header
          width: parent.width
          spacing: Style.space(12)

          PanelHero {
            width: parent.width
            title: "Omabump"
            meta: Model.heroMeta(root.tr, checker.summary, root.settingsOpen, root.checkedText)
            foreground: root.foreground
            fontFamily: root.fontFamily

            trailingControl: Component {
              Row {
                spacing: Style.spacing.xs

                // The header buttons sit at the card's right edge, and a
                // centred tooltip would run past it (and off a screen the
                // panel hugs), so these two keep their tooltip's right edge
                // on the button instead of using PanelActionButton's own.
                PanelActionButton {
                  id: refreshButton
                  property bool hot: false
                  visible: !root.settingsOpen
                  enabled: !checker.checking
                  iconText: "󰑐"
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  onHovered: function(isHovered) { hot = isHovered }
                  onClicked: root.refreshNow()

                  PanelToolTip {
                    visible: refreshButton.hot
                    text: root.t("panel.refreshTip", [root.checkedText])
                    fontFamily: root.fontFamily
                    // Wraps past the cards' width.
                    width: Math.min(implicitWidth, root.cardMaxWidth)
                    // The edge the button sits on: the left one, mirrored.
                    x: refreshButton.LayoutMirroring.enabled ? 0 : refreshButton.width - width
                  }
                }

                PanelActionButton {
                  id: gearButton
                  property bool hot: false
                  iconText: "󰒓"
                  bordered: root.settingsOpen
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  onHovered: function(isHovered) { hot = isHovered }
                  onClicked: root.showSettings(!root.settingsOpen, false)

                  PanelToolTip {
                    visible: gearButton.hot
                    text: root.t(root.settingsOpen ? "panel.backTip" : "panel.settingsTip")
                    fontFamily: root.fontFamily
                    width: Math.min(implicitWidth, root.cardMaxWidth)
                    x:gearButton.LayoutMirroring.enabled ? 0 : gearButton.width - width
                  }
                }
              }
            }

            iconComponent: Component {
              Text {
                textFormat: Text.PlainText
                text: root.glyph
                color: root.iconLevel !== "" ? root.iconColor : root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.display
              }
            }
          }

          // Why the hero says Check failed, or that the result is not fresh.
          Text {
            textFormat: Text.PlainText
            visible: !root.settingsOpen && text !== ""
            width: parent.width
            text: checker.failureText !== "" ? checker.failureText
              : Model.pkgsNoteText(root.tr, { note: checker.pkgsNote, noteParts: checker.pkgsNoteParts })
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
          }

          PanelSeparator { foreground: root.foreground }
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

            Column {
              visible: !root.settingsOpen && root.desktopApps.length + root.cliApps.length === 0
              width: parent.width
              topPadding: Style.space(24)
              bottomPadding: Style.space(24)
              spacing: Style.spacing.sm

              Text {
                textFormat: Text.PlainText
                width: parent.width
                text: root.t(checker.checking ? "panel.checkingEmpty" : "panel.empty")
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
              }

              Text {
                textFormat: Text.PlainText
                visible: !checker.checking
                width: parent.width
                text: root.t("panel.emptyHint")
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
              }
            }

            Column {
              id: desktopSection
              visible: !root.settingsOpen && root.desktopApps.length > 0
              width: parent.width
              spacing: Style.space(10)

              PanelSectionHeader {
                text: root.t("panel.desktopSection")
                foreground: root.foreground
                fontFamily: root.fontFamily
              }

              Column {
                id: desktopRows
                width: parent.width
                spacing: Style.spacing.xxs

                Repeater {
                  id: desktopRepeater
                  model: root.rowsShown ? root.desktopApps : []

                  AppRow {
                    required property var modelData
                    required property int index
                    width: parent.width
                    app: modelData
                    rowIndex: root.layout.offsets.desktop + index
                  }
                }
              }
            }

            PanelSeparator {
              visible: !root.settingsOpen && root.desktopApps.length > 0 && root.cliApps.length > 0
              foreground: root.foreground
            }

            Column {
              id: cliSection
              visible: !root.settingsOpen && root.cliApps.length > 0
              width: parent.width
              spacing: Style.space(10)

              PanelSectionHeader {
                text: root.t("panel.cliSection")
                foreground: root.foreground
                fontFamily: root.fontFamily
              }

              Column {
                id: cliRows
                width: parent.width
                spacing: Style.spacing.xxs

                Repeater {
                  id: cliRepeater
                  model: root.rowsShown ? root.cliApps : []

                  AppRow {
                    required property var modelData
                    required property int index
                    width: parent.width
                    app: modelData
                    rowIndex: root.layout.offsets.cli + index
                  }
                }
              }
            }

            PanelSeparator {
              visible: !root.settingsOpen && root.pluginApps.length > 0 && root.desktopApps.length + root.cliApps.length > 0
              foreground: root.foreground
            }

            // omarchy update does not update plugins, so Omabump says when
            // a newer release of itself exists.
            Column {
              id: pluginSection
              visible: !root.settingsOpen && root.pluginApps.length > 0
              width: parent.width
              spacing: Style.space(10)

              PanelSectionHeader {
                text: root.t("panel.pluginSection")
                foreground: root.foreground
                fontFamily: root.fontFamily
              }

              Column {
                id: pluginRows
                width: parent.width
                spacing: Style.spacing.xxs

                Repeater {
                  id: pluginRepeater
                  model: root.rowsShown ? root.pluginApps : []

                  AppRow {
                    required property var modelData
                    required property int index
                    width: parent.width
                    app: modelData
                    rowIndex: root.layout.offsets.plugin + index
                  }
                }
              }
            }

            Column {
              id: settingsSection
              visible: root.settingsOpen
              width: parent.width
              spacing: Style.space(6)

              // Laid out like a Toggle row, with the stock dropdown where the
              // switch would be.
              BorderSurface {
                id: intervalSurface
                readonly property bool hot: root.cursorActive && root.settingIndex === root.settingsLayout.intervalRow
                width: parent.width
                implicitHeight: Math.max(54, intervalTitle.implicitHeight + Style.spacing.huge)
                radius: Style.cornerRadius
                color: Style.controlFill(false, hot, root.foreground, Commons.Color.accent)
                borderSpec: Border.controlSpec(hot ? "hover-cursor" : "normal", root.foreground, Commons.Color.accent)

                HoverHandler {
                  onHoveredChanged: if (hovered) {
                    root.cursorActive = true
                    root.settingIndex = root.settingsLayout.intervalRow
                  }
                }

                Text {
                  id: intervalTitle
                  textFormat: Text.PlainText
                  anchors.left: parent.left
                  anchors.right: intervalDropdown.left
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.leftMargin: intervalSurface.borderLeft + Style.spacing.rowPaddingX
                  anchors.rightMargin: Style.spacing.rowPaddingX
                  text: root.t("settings.interval")
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                  elide: Text.ElideRight
                }

                Dropdown {
                  id: intervalDropdown
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.rightMargin: intervalSurface.borderRight + Style.spacing.rowPaddingX
                  width: Style.space(110)
                  showLabel: false
                  options: Model.intervalOptions(root.tr, root.intervalChoices, checker.refreshIntervalSec)
                  value: String(checker.refreshIntervalSec)
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  onChanged: function(v) {
                    root.setSetting("refreshIntervalSec", Number(v))
                    // A pick assigns value, which ends the binding above; put
                    // it back so a later change from shell.json still shows.
                    intervalDropdown.value = Qt.binding(function() { return String(checker.refreshIntervalSec) })
                  }
                  onPopupOpenChanged: if (!popupOpen) Qt.callLater(function() { keyCatcher.forceActiveFocus() })
                }
              }

              Repeater {
                id: settingsRepeater
                model: root.settingRows

                Toggle {
                  required property var modelData
                  required property int index
                  width: parent.width
                  label: modelData.label
                  description: modelData.description
                  checked: root.settingOn(modelData)
                  hasCursor: root.cursorActive && root.settingIndex === root.settingsLayout.toggleOffset + index
                  titleSize: Style.font.body
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  onHovered: function(on) {
                    if (!on) return
                    root.cursorActive = true
                    root.settingIndex = root.settingsLayout.toggleOffset + index
                  }
                  onClicked: root.setSetting(modelData.key, !root.settingOn(modelData))
                }
              }

              // Muted and skipped rows, undone one by one on their own row
              // (m, K) or all at once here.
              BorderSurface {
                id: quietSurface
                readonly property bool hot: root.cursorActive && root.settingIndex === root.settingsLayout.quietRow
                visible: root.quietText !== ""
                width: parent.width
                implicitHeight: Math.max(54, quietLabel.implicitHeight + Style.spacing.huge)
                radius: Style.cornerRadius
                color: Style.controlFill(false, hot, root.foreground, Commons.Color.accent)
                borderSpec: Border.controlSpec(hot ? "hover-cursor" : "normal", root.foreground, Commons.Color.accent)

                HoverHandler {
                  onHoveredChanged: if (hovered) {
                    root.cursorActive = true
                    root.settingIndex = root.settingsLayout.quietRow
                  }
                }

                Text {
                  id: quietLabel
                  textFormat: Text.PlainText
                  anchors.left: parent.left
                  anchors.right: clearButton.left
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.leftMargin: quietSurface.borderLeft + Style.spacing.rowPaddingX
                  anchors.rightMargin: Style.spacing.rowPaddingX
                  text: root.quietText
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                  maximumLineCount: 3
                  elide: Text.ElideRight
                }

                Button {
                  id: clearButton
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.rightMargin: quietSurface.borderRight + Style.spacing.rowPaddingX
                  text: root.t("settings.clear")
                  bordered: true
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  fontSize: Style.font.bodySmall
                  tooltipText: root.t("settings.clearTip")
                  onClicked: root.clearQuiet()
                }
              }
            }
          }
        }

        Column {
          id: footer
          width: parent.width

          Text {
            textFormat: Text.PlainText
            width: parent.width
            text: Model.hintText(root.tr, root.settingsOpen, root.cursorActive ? root.selectedApp() : null, root.orderedApps.length,
              checker.mutedApps, checker.skippedVersions,
              root.cursorActive ? Model.buildStep(root.selectedApp(), checker.buildAhead, root.buildExplained) : "")
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
          }

          Text {
            textFormat: Text.PlainText
            visible: text !== ""
            width: parent.width
            text: Model.followingText(root.tr, checker.summary)
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
          }
        }
      }
    }
  }

  // A row's card beside the panel: the row's (Model.rowCard) or one of its
  // buttons' (Model.updateCard and the others). The shell's own tooltip,
  // a popup the panel's window (the whole screen) draws above everything,
  // so it can sit outside the panel's card: Model.cardPlace puts it beside
  // the card, level with the row, else below the row. card is kept while
  // hot is false, so the card does not empty as it fades out.
  component SideTip: PanelToolTip {
    id: tip
    property Item row: null
    property bool hot: false
    property var card: null
    Binding on card {
      when: tip.hot
      value: tip.cardNow
      restoreMode: Binding.RestoreNone
    }
    property var cardNow: null
    readonly property var versions: tip.card && tip.card.versions ? tip.card.versions : []
    readonly property var lines: tip.card && tip.card.lines ? tip.card.lines : []

    readonly property color ink: Commons.Color.tooltip ? Commons.Color.tooltip.text : root.foreground
    readonly property color paper: Commons.Color.tooltip ? Commons.Color.tooltip.background : root.surface
    readonly property color faint: Qt.tint(Qt.rgba(tip.paper.r, tip.paper.g, tip.paper.b, 1), Util.alpha(tip.ink, 0.6))
    readonly property real padX: Style.space(12)
    readonly property real padY: Style.space(8)
    readonly property real gutter: Style.space(12)

    function tone(name) {
      return name === "urgent" ? root.urgent : name === "warning" ? root.warning : name === "dim" ? tip.faint : tip.ink
    }
    // A version, and what it is when it is something (stale, skipped).
    function valueText(v) { return v.value + (v.tag !== "" ? "  · " + v.tag : "") }
    function widest(list, field, metrics) {
      var w = 0
      for (var i = 0; i < list.length; i++) if (list[i][field] !== "") w = Math.max(w, metrics.advanceWidth(list[i][field]))
      return Math.ceil(w)
    }
    // How wide the text wants the card, unwrapped.
    readonly property real labelWidth: tip.widest(tip.versions, "label", textMetrics)
    readonly property real keyWidth: tip.widest(tip.lines, "key", keyMetrics)
    readonly property real natural: {
      var w = tip.card && tip.card.title ? titleMetrics.advanceWidth(tip.card.title + "  " + tip.card.tag) : 0
      for (var i = 0; i < tip.versions.length; i++)
        w = Math.max(w, tip.labelWidth + tip.gutter + textMetrics.advanceWidth(tip.valueText(tip.versions[i])))
      for (var j = 0; j < tip.lines.length; j++)
        w = Math.max(w, (tip.lines[j].key !== "" ? tip.keyWidth + tip.gutter : 0) + textMetrics.advanceWidth(tip.lines[j].text))
      return Math.ceil(w) + tip.padX * 2 + 2
    }
    // Placed again when the rows scroll (the keyboard's cursor scrolls them
    // into view) or the panel's card moves or resizes.
    readonly property var place: tip.hot && tip.row && isFinite(tip.natural)
      ? root.cardPlace(tip.row, tip.natural, [panelFlick.contentY, panel.cardOrigin, panel.contentWidth]) : null
    Binding on x { when: tip.place !== null; value: tip.place ? tip.place.x : 0; restoreMode: Binding.RestoreNone }
    Binding on y { when: tip.place !== null; value: tip.place ? tip.place.y : 0; restoreMode: Binding.RestoreNone }
    Binding on width { when: tip.place !== null; value: tip.place ? tip.place.width : 0; restoreMode: Binding.RestoreNone }
    readonly property real inner: tip.width - tip.padX * 2

    visible: tip.hot && tip.card !== null && tip.lines.length + tip.versions.length > 0
    fontFamily: root.fontFamily
    // Kept on screen: a tall card by a low row moves up.
    margins: Style.space(6)

    FontMetrics { id: textMetrics; font.family: root.fontFamily; font.pixelSize: Style.font.bodySmall }
    FontMetrics { id: keyMetrics; font.family: root.fontFamily; font.pixelSize: Style.font.bodySmall; font.bold: true }
    FontMetrics { id: titleMetrics; font.family: root.fontFamily; font.pixelSize: Style.font.body; font.bold: true }

    contentItem: Column {
      // The popup is not the panel's child: it mirrors on its own.
      LayoutMirroring.enabled: root.rightToLeft
      LayoutMirroring.childrenInherit: true
      spacing: Style.space(6)
      topPadding: tip.padY
      bottomPadding: tip.padY
      leftPadding: tip.padX
      rightPadding: tip.padX

      // The row's name, and that it is muted.
      Row {
        visible: !!tip.card && tip.card.title !== ""
        spacing: Style.spacing.sm
        Text {
          id: titleText
          textFormat: Text.PlainText
          width: Math.min(implicitWidth, tip.inner - (mutedTag.visible ? mutedTag.implicitWidth + parent.spacing : 0))
          text: tip.card ? tip.card.title : ""
          color: tip.ink
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          font.bold: true
          elide: Text.ElideRight
        }
        Text {
          id: mutedTag
          textFormat: Text.PlainText
          anchors.baseline: titleText.baseline
          visible: text !== ""
          text: tip.card ? tip.card.tag : ""
          color: tip.faint
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

      // The versions: what each is, then the version in the row's colour.
      Column {
        visible: tip.versions.length > 0
        spacing: Style.space(2)
        Repeater {
          model: tip.versions
          Row {
            required property var modelData
            spacing: tip.gutter
            Text {
              textFormat: Text.PlainText
              width: tip.labelWidth
              text: modelData.label
              color: tip.faint
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }
            Text {
              textFormat: Text.PlainText
              width: tip.inner - tip.labelWidth - tip.gutter
              text: tip.valueText(modelData)
              color: tip.tone(modelData.tone)
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.bold: modelData.tone === "urgent"
              wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            }
          }
        }
      }

      // The note and what the keys do: a key, then the sentence.
      Repeater {
        model: tip.lines
        Row {
          required property var modelData
          spacing: modelData.key !== "" ? tip.gutter : 0
          Text {
            textFormat: Text.PlainText
            visible: modelData.key !== ""
            width: tip.keyWidth
            text: modelData.key
            color: tip.ink
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
            font.bold: true
          }
          Text {
            textFormat: Text.PlainText
            width: tip.inner - (modelData.key !== "" ? tip.keyWidth + tip.gutter : 0)
            text: modelData.text
            color: tip.ink
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
            wrapMode: Text.WordWrap
          }
        }
      }
    }
  }

  // The installed version, and the newer one in the colour of what it is
  // (Model.latestTone), as the row shows them on the right; under the
  // name while the row's buttons hold the right. The installed one gives
  // way first when they do not fit.
  component RowVersions: RowLayout {
    id: versions
    property var app: null
    property bool quiet: false
    property bool skipped: false
    // Under the action buttons there is no room for two long versions:
    // only the newer one then, the installed one is in the row's card.
    property bool newestOnly: false
    readonly property bool hasNewer: !!app && app.updateAvailable === true
    spacing: Style.spacing.sm

    Text {
      textFormat: Text.PlainText
      visible: !(versions.newestOnly && versions.hasNewer)
      Layout.fillWidth: true
      Layout.maximumWidth: implicitWidth
      text: Model.installedText(root.tr, versions.app)
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
      elide: Text.ElideRight
    }

    Text {
      textFormat: Text.PlainText
      visible: versions.hasNewer
      // Under the buttons it gives way to them (Update and Build now
      // together leave little room); the card has it whole.
      Layout.fillWidth: versions.newestOnly
      Layout.minimumWidth: versions.newestOnly ? 0 : implicitWidth
      Layout.maximumWidth: implicitWidth
      elide: Text.ElideRight
      text: versions.app ? root.forwardGlyph + " " + versions.app.latest : ""
      // Red and bold for a release Update installs from here, which is
      // what the header and the bar icon count; the warning colour for
      // one only the vendor has (Model.latestTone). A newer one Omabump
      // does not install (updated elsewhere, no install path) is plain.
      readonly property string tone: Model.latestTone(versions.app, versions.quiet)
      color: tone === "dim" ? root.dim : tone === "urgent" ? root.urgent : tone === "warning" ? root.warning : root.foreground
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
      font.bold: tone === "urgent"
    }

    Text {
      textFormat: Text.PlainText
      visible: versions.skipped
      Layout.minimumWidth: implicitWidth
      text: root.t("row.skipped")
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  // One line per app: mark, name, version. A second dim line only for an
  // exception. The row's action shows only while it holds the cursor, in
  // place of the version, and the second line then shows the newer one
  // alone: the installed one and the exception it covers are in the
  // row's card. A row is as tall as its
  // buttons, so its height stays as the cursor moves.
  component AppRow: CursorSurface {
    id: appRow
    property var app: null
    property int rowIndex: 0
    readonly property bool hasUpdate: !!app && app.updateAvailable === true
    readonly property bool updatable: Model.updatable(app)
    readonly property bool switchable: Model.switchable(app) && !updatable
    readonly property string buildStep: Model.buildStep(app, checker.buildAhead, root.buildExplained)
    readonly property bool hasNotes: Model.notesUrl(app) !== ""
    // The text buttons the row shows: Update, Build now, Switch.
    readonly property int textButtons: !showAction ? 0
      : (updatable ? 1 : 0) + (buildStep !== "" ? 1 : 0) + (switchable ? 1 : 0)
    readonly property bool showAction: hasCursor && (updatable || switchable || buildStep !== "")
    readonly property bool muted: Model.isMuted(checker.mutedApps, app)
    readonly property bool quiet: Model.isQuiet(checker.mutedApps, checker.skippedVersions, app)
    readonly property bool skipped: Model.isSkipped(checker.skippedVersions, app)
    readonly property var actionNote: app ? root.actionNotes[app.pkg] || null : null
    readonly property string extra: Model.extraLine(root.tr, app, actionNote)
    // While the buttons hold the right, the versions go under the name. A
    // note the last key made (what Build now does, why Skip did nothing)
    // stays there instead: it answers that key.
    readonly property bool versionsBelow: showAction && !actionNote
    // The button under the pointer, whose card shows instead of the row's.
    property string hoveredButton: ""
    function hoverButton(name, on) {
      if (on) {
        hoveredButton = name
        root.keyCursor = false
      } else if (hoveredButton === name) hoveredButton = ""
    }
    // A button that goes away under the pointer may never say it was left.
    onHasCursorChanged: hoveredButton = ""
    onShowActionChanged: hoveredButton = ""
    onUpdatableChanged: hoveredButton = ""
    onSwitchableChanged: hoveredButton = ""
    onBuildStepChanged: hoveredButton = ""
    onHasUpdateChanged: hoveredButton = ""
    onHasNotesChanged: hoveredButton = ""

    hasCursor: root.cursorActive && root.rowIndex === rowIndex
    foreground: root.foreground
    // Room for two lines on every row, so the versions moving under the
    // name do not make it taller.
    implicitHeight: Math.max(rowContent.implicitHeight, updateButton.implicitHeight, root.twoLineHeight) + Style.spacing.rowPaddingX

    MouseArea {
      id: rowMouse
      anchors.fill: parent
      hoverEnabled: true
      acceptedButtons: Qt.NoButton
      onPositionChanged: function(mouse) {
        if (!pointerGate.moved(rowMouse, mouse.x, mouse.y)) return
        root.cursorActive = true
        root.rowIndex = appRow.rowIndex
        root.cursorMoved = true
        root.keyCursor = false
      }
    }

    // The card of the row under the pointer, or, after a key moved the
    // cursor, of the cursor's row: one card at a time.
    SideTip {
      id: rowTip
      row: appRow
      hot: appRow.hoveredButton !== ""
        || (root.keyCursor ? appRow.hasCursor && !root.settingsOpen : rowMouse.containsMouse)
      // Worded only while it may show.
      cardNow: {
        if (!rowTip.hot) return null
        var app = appRow.app, button = appRow.hoveredButton
        if (button === "update") return Model.updateCard(root.tr, app)
        if (button === "build") return Model.buildCard(root.tr, app, appRow.buildStep)
        if (button === "switch") return Model.switchCard(root.tr, app)
        if (button === "skip") return Model.skipCard(root.tr, checker.skippedVersions, app)
        if (button === "mute") return Model.muteCard(root.tr, checker.mutedApps, app)
        if (button === "notes") return Model.notesCard(root.tr, app)
        return Model.rowCard(root.tr, app, checker.mutedApps, checker.skippedVersions, checker.pkgsCommit)
      }
    }

    RowLayout {
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(10)

      Item {
        Layout.alignment: Qt.AlignVCenter
        implicitWidth: Style.font.icon
        implicitHeight: Style.font.icon
        opacity: appRow.muted ? 0.55 : 1

        Image {
          id: mark
          anchors.fill: parent
          source: root.iconUrl(appRow.app)
          sourceSize.width: Style.font.icon * 2
          sourceSize.height: Style.font.icon * 2
          fillMode: Image.PreserveAspectFit
          mipmap: true
        }

        // Centred by its ink: a Nerd Font icon draws wider than its one-cell
        // advance, so centring the advance puts it off the column the
        // marks share. On a whole pixel: text drawn between two renders soft.
        Text {
          id: fallbackMark
          textFormat: Text.PlainText
          x: Math.round((parent.width - fallbackInk.tightBoundingRect.width) / 2 - fallbackInk.tightBoundingRect.x)
          y: Math.round((parent.height - fallbackInk.tightBoundingRect.height) / 2 - fallbackInk.tightBoundingRect.y - baselineOffset)
          visible: mark.status !== Image.Ready
          text: !appRow.app ? "" : Model.rowSection(appRow.app) === "cli" ? root.cliMark
            : Model.rowSection(appRow.app) === "plugin" ? root.glyph : root.appMark
          color: root.foreground
          font.family: root.fontFamily
          font.pixelSize: Style.font.icon

          TextMetrics {
            id: fallbackInk
            font: fallbackMark.font
            text: fallbackMark.text
          }
        }
      }

      ColumnLayout {
        id: rowContent
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignVCenter
        spacing: Style.space(1)

        Text {
          textFormat: Text.PlainText
          Layout.fillWidth: true
          text: appRow.app ? String(appRow.app.label || appRow.app.pkg) + (appRow.muted ? "  󰖁" : "") : ""
          color: appRow.muted ? root.dim : root.foreground
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
        }

        Text {
          textFormat: Text.PlainText
          visible: appRow.extra !== "" && !appRow.versionsBelow
          Layout.fillWidth: true
          text: appRow.extra
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          // An action's note (what Build now does) is read whole.
          wrapMode: appRow.actionNote ? Text.WordWrap : Text.NoWrap
          maximumLineCount: appRow.actionNote ? 5 : 1
          elide: Text.ElideRight
        }

        RowVersions {
          visible: appRow.versionsBelow
          Layout.fillWidth: true
          app: appRow.app
          newestOnly: true
          quiet: appRow.quiet
          skipped: appRow.skipped
        }
      }

      RowVersions {
        visible: !appRow.showAction
        Layout.fillWidth: false
        Layout.alignment: Qt.AlignVCenter
        app: appRow.app
        quiet: appRow.quiet
        skipped: appRow.skipped
      }

      // The buttons' cards are the row's (SideTip), not their own tooltips.
      Button {
        id: updateButton
        visible: appRow.showAction && appRow.updatable
        Layout.alignment: Qt.AlignVCenter
        text: root.t("row.update")
        bordered: true
        foreground: root.urgent
        fontFamily: root.fontFamily
        fontSize: Style.font.bodySmall
        onHovered: function(on) { appRow.hoverButton("update", on) }
        onClicked: root.updateApp(appRow.app)
      }

      // Build now: secondary to Update, in the warning tone.
      Button {
        visible: appRow.showAction && appRow.buildStep !== ""
        Layout.alignment: Qt.AlignVCenter
        text: Model.buildButtonText(root.tr, appRow.buildStep)
        bordered: true
        foreground: root.warning
        fontFamily: root.fontFamily
        fontSize: Style.font.bodySmall
        onHovered: function(on) { appRow.hoverButton("build", on) }
        onClicked: root.buildApp(appRow.app)
      }

      Button {
        visible: appRow.showAction && appRow.switchable
        Layout.alignment: Qt.AlignVCenter
        text: root.t("row.switch")
        bordered: true
        foreground: root.foreground
        fontFamily: root.fontFamily
        fontSize: Style.font.bodySmall
        onHovered: function(on) { appRow.hoverButton("switch", on) }
        onClicked: root.switchApp(appRow.app)
      }

      // The release notes of the newer version, in the browser. Not beside
      // two of Update, Build now and Switch, which leave the name no room:
      // n and the row's card have them there.
      PanelActionButton {
        visible: appRow.hasCursor && appRow.hasNotes && appRow.textButtons < 2
        Layout.alignment: Qt.AlignVCenter
        iconText: "󰧮"
        foreground: root.dim
        fontFamily: root.fontFamily
        onHovered: function(on) { appRow.hoverButton("notes", on) }
        onClicked: root.openNotes(appRow.app)
      }

      PanelActionButton {
        visible: appRow.hasCursor && appRow.hasUpdate
        Layout.alignment: Qt.AlignVCenter
        iconText: "󰒭"
        bordered: appRow.skipped
        foreground: appRow.skipped ? root.foreground : root.dim
        fontFamily: root.fontFamily
        onHovered: function(on) { appRow.hoverButton("skip", on) }
        onClicked: root.toggleSkip(appRow.app)
      }

      PanelActionButton {
        visible: appRow.hasCursor
        Layout.alignment: Qt.AlignVCenter
        iconText: "󰖁"
        bordered: appRow.muted
        foreground: appRow.muted ? root.foreground : root.dim
        fontFamily: root.fontFamily
        onHovered: function(on) { appRow.hoverButton("mute", on) }
        onClicked: root.toggleMute(appRow.app)
      }
    }
  }
}
