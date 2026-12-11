pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model
import "." as Omabump

// The settings view, which swaps in for the app list. Its rows are the
// check interval dropdown, then the toggles in rows, then the "Muted: …"
// line with its Clear button while it lists any (Model.settingsLayout).
// The dropdown comes first because the stock Dropdown always opens
// downward: here its list falls over the toggles, inside the card,
// instead of past its bottom.
Column {
  id: view
  property Omabump.PanelLook look: null
  // The widget's settings as the bar hands them over, and the checker's
  // reading of them (Main.qml).
  property var settings: ({})
  property var apps: []
  property var mutedApps: []
  property var skippedVersions: ({})
  property int refreshIntervalSec: Model.defaults.refreshIntervalSec
  // The panel's cursor: whether it shows, and the row it is on.
  property bool cursorActive: false
  property int settingIndex: 0

  // The pointer moved onto the row at index.
  signal pointed(int index)
  // A toggle or the interval changed: the setting key to value.
  signal changeRequested(string key, var value)
  // Clear on the quiet line.
  signal clearRequested()
  // The interval's list closed: the keys go back to the panel.
  signal dropdownClosed()

  readonly property var rows: [
    { key: "showCli", fallback: Model.defaults.showCli, label: look.t("settings.showCli"), description: look.t("settings.showCliNote") },
    { key: "barIconOnlyWithUpdates", fallback: Model.defaults.barIconOnlyWithUpdates, label: look.t("settings.iconOnly"), description: look.t("settings.iconOnlyNote") },
    { key: "notify", fallback: Model.defaults.notify, label: look.t("settings.notify"), description: "" },
    { key: "buildAhead", fallback: Model.defaults.buildAhead, label: look.t("settings.buildAhead"), description: look.t("settings.buildAheadNote") }
  ]
  readonly property string quietText: Model.quietText(look.tr, apps, mutedApps, skippedVersions)
  // Which row is which: the interval, the toggles, then the quiet line.
  readonly property var layout: Model.settingsLayout(rows.length, quietText !== "")
  readonly property var intervalChoices: [300, 900, 1800, 3600, 21600, 86400]
  // The open dropdown list takes the keys until it closes.
  readonly property bool dropdownOpen: intervalDropdown.popupOpen

  function settingOn(row) { return Model.boolSetting(view.settings, row.key, row.fallback) }

  // The row item at index, for the panel's cursor.
  function itemAt(index) {
    if (index === view.layout.intervalRow) return intervalSurface
    if (index === view.layout.quietRow) return quietSurface
    return toggles.itemAt(index - view.layout.toggleOffset)
  }

  // Enter on the row at index.
  function activate(index) {
    if (index === view.layout.intervalRow) {
      intervalDropdown.open()
      return
    }
    // The quiet row is hidden while it has nothing to list.
    if (index === view.layout.quietRow) {
      if (view.quietText !== "") view.clearRequested()
      return
    }
    var row = view.rows[index - view.layout.toggleOffset]
    view.changeRequested(row.key, !view.settingOn(row))
  }

  spacing: Style.space(6)

  // A row laid out like a Toggle row, around a control of its own.
  component SettingSurface: BorderSurface {
    id: surface
    // The row's index in the cursor's order.
    property int row: -1
    readonly property bool hot: view.cursorActive && view.settingIndex === surface.row
    width: parent.width
    radius: Style.cornerRadius
    color: Style.controlFill(false, hot, view.look.foreground, Commons.Color.accent)
    borderSpec: Border.controlSpec(hot ? "hover-cursor" : "normal", view.look.foreground, Commons.Color.accent)

    HoverHandler {
      onHoveredChanged: if (hovered) view.pointed(surface.row)
    }
  }

  // With the stock dropdown where the switch would be.
  SettingSurface {
    id: intervalSurface
    row: view.layout.intervalRow
    implicitHeight: Math.max(54, intervalTitle.implicitHeight + Style.spacing.huge)

    Text {
      id: intervalTitle
      textFormat: Text.PlainText
      anchors.left: parent.left
      anchors.right: intervalDropdown.left
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: intervalSurface.borderLeft + Style.spacing.rowPaddingX
      anchors.rightMargin: Style.spacing.rowPaddingX
      text: view.look.t("settings.interval")
      color: view.look.foreground
      font.family: view.look.fontFamily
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
      options: Model.intervalOptions(view.look.tr, view.intervalChoices, view.refreshIntervalSec)
      value: String(view.refreshIntervalSec)
      foreground: view.look.foreground
      fontFamily: view.look.fontFamily
      onChanged: function(v) {
        view.changeRequested("refreshIntervalSec", Number(v))
        // A pick assigns value, which ends the binding above; put
        // it back so a later change from shell.json still shows.
        intervalDropdown.value = Qt.binding(function() { return String(view.refreshIntervalSec) })
      }
      onPopupOpenChanged: if (!popupOpen) view.dropdownClosed()
    }
  }

  Repeater {
    id: toggles
    model: view.rows

    Toggle {
      required property var modelData
      required property int index
      width: parent.width
      label: modelData.label
      description: modelData.description
      checked: view.settingOn(modelData)
      hasCursor: view.cursorActive && view.settingIndex === view.layout.toggleOffset + index
      titleSize: Style.font.body
      foreground: view.look.foreground
      fontFamily: view.look.fontFamily
      onHovered: function(on) {
        if (!on) return
        view.pointed(view.layout.toggleOffset + index)
      }
      onClicked: view.changeRequested(modelData.key, !view.settingOn(modelData))
    }
  }

  // Muted and skipped rows, undone one by one on their own row
  // (m, K) or all at once here.
  SettingSurface {
    id: quietSurface
    row: view.layout.quietRow
    visible: view.quietText !== ""
    implicitHeight: Math.max(54, quietLabel.implicitHeight + Style.spacing.huge)

    Text {
      id: quietLabel
      textFormat: Text.PlainText
      anchors.left: parent.left
      anchors.right: clearButton.left
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: quietSurface.borderLeft + Style.spacing.rowPaddingX
      anchors.rightMargin: Style.spacing.rowPaddingX
      text: view.quietText
      color: view.look.dim
      font.family: view.look.fontFamily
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
      text: view.look.t("settings.clear")
      bordered: true
      foreground: view.look.foreground
      fontFamily: view.look.fontFamily
      fontSize: Style.font.bodySmall
      tooltipText: view.look.t("settings.clearTip")
      onClicked: view.clearRequested()
    }
  }
}
