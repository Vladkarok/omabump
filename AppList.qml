pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import "Model.js" as Model
import "." as Omabump

// The app list: desktop apps, the CLI tools, then Omabump's own row while
// it has something to say (Model.panelLayout), each section under its
// header, or what to do while there are none. The settings view takes its
// place while it is open.
Column {
  id: list
  property Omabump.PanelLook look: null
  // Model.panelLayout's answer: the rows by section, and where each
  // section starts in the cursor's order.
  property var layout: ({ desktop: [], cli: [], plugin: [], rows: [], offsets: { desktop: 0, cli: 0, plugin: 0 } })
  // Number of installed CLI rows currently hidden by Show CLI tools = false.
  property int hiddenCliCount: 0
  // The rows are built only while this is true (Panel.qml's rowsShown).
  property bool rowsShown: false
  property bool checking: false
  // What every row reads (AppRow's properties of the same names).
  property bool cursorActive: false
  property int cursorIndex: 0
  property bool keyCursor: false
  property bool settingsOpen: false
  property Omabump.PointerGate pointerGate: null
  property var cardFrame: null
  property bool buildAhead: false
  property var mutedApps: []
  property var skippedVersions: ({})
  property var actionNotes: ({})
  property string buildExplained: ""

  // The pointer moved onto the row at index (in the cursor's order).
  signal rowPointed(int index)
  // The pointer is on one of a row's buttons.
  signal buttonHovered()
  // A row's button was pressed (AppRow's actionRequested).
  signal actionRequested(string action, var app)

  readonly property var sections: ({ desktop: desktopSection, cli: cliSection, plugin: pluginSection })

  // The row item at index in the cursor's order: Model.rowPlace names the
  // section, and each has its own Repeater.
  function rowItem(index) {
    var place = Model.rowPlace(list.layout, index)
    return list.sections[place.section].rowAt(place.index)
  }

  // The section whose first row is at index: its header comes into view
  // with that row.
  function firstRowSection(index) {
    var place = Model.rowPlace(list.layout, index)
    return place.first ? list.sections[place.section] : null
  }

  // Lays the columns out now, innermost first (Panel.qml's
  // ensureCursorVisible).
  function forceLayouts() {
    var all = [desktopSection, cliSection, pluginSection]
    for (var i = 0; i < all.length; i++) all[i].forceRowsLayout()
    for (var j = 0; j < all.length; j++) all[j].forceLayout()
    list.forceLayout()
  }

  spacing: Style.space(12)

  // A section: its header, then its rows.
  component AppSection: Column {
    id: section
    property string title: ""
    property var apps: []
    // The cursor index of its first row.
    property int offset: 0
    function rowAt(index) { return repeater.itemAt(index) }
    function forceRowsLayout() { rows.forceLayout() }

    visible: section.apps.length > 0
    width: parent.width
    spacing: Style.space(10)

    PanelSectionHeader {
      width: parent.width
      horizontalAlignment: Text.AlignLeft
      text: section.title
      foreground: list.look.foreground
      fontFamily: list.look.fontFamily
    }

    Column {
      id: rows
      width: parent.width
      spacing: Style.spacing.xxs

      Repeater {
        id: repeater
        model: list.rowsShown ? section.apps : []

        Omabump.AppRow {
          id: row
          required property var modelData
          required property int index
          width: parent.width
          look: list.look
          app: modelData
          rowIndex: section.offset + index
          cursorActive: list.cursorActive
          cursorIndex: list.cursorIndex
          keyCursor: list.keyCursor
          settingsOpen: list.settingsOpen
          pointerGate: list.pointerGate
          cardFrame: list.cardFrame
          buildAhead: list.buildAhead
          mutedApps: list.mutedApps
          skippedVersions: list.skippedVersions
          actionNotes: list.actionNotes
          buildExplained: list.buildExplained
          onPointed: list.rowPointed(row.rowIndex)
          onButtonHovered: list.buttonHovered()
          onActionRequested: function(action) { list.actionRequested(action, row.app) }
        }
      }
    }
  }

  Column {
    visible: list.layout.desktop.length + list.layout.cli.length === 0
    width: parent.width
    topPadding: Style.space(24)
    bottomPadding: Style.space(24)
    spacing: Style.spacing.sm

    Text {
      textFormat: Text.PlainText
      width: parent.width
      text: list.look.t(list.checking ? "panel.checkingEmpty"
        : list.hiddenCliCount > 0 ? "panel.cliHidden" : "panel.empty")
      color: list.look.dim
      font.family: list.look.fontFamily
      font.pixelSize: Style.font.body
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
    }

    Text {
      textFormat: Text.PlainText
      visible: !list.checking
      width: parent.width
      text: list.look.t(list.hiddenCliCount > 0 ? "panel.cliHiddenHint" : "panel.emptyHint")
      color: list.look.dim
      font.family: list.look.fontFamily
      font.pixelSize: Style.font.caption
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
    }
  }

  AppSection {
    id: desktopSection
    title: list.look.t("panel.desktopSection")
    apps: list.layout.desktop
    offset: list.layout.offsets.desktop
  }

  PanelSeparator {
    visible: list.layout.desktop.length > 0 && list.layout.cli.length > 0
    foreground: list.look.foreground
  }

  AppSection {
    id: cliSection
    title: list.look.t("panel.cliSection")
    apps: list.layout.cli
    offset: list.layout.offsets.cli
  }

  PanelSeparator {
    visible: list.layout.plugin.length > 0 && list.layout.desktop.length + list.layout.cli.length > 0
    foreground: list.look.foreground
  }

  // omarchy update does not update plugins, so Omabump says when
  // a newer release of itself exists.
  AppSection {
    id: pluginSection
    title: list.look.t("panel.pluginSection")
    apps: list.layout.plugin
    offset: list.layout.offsets.plugin
  }
}
