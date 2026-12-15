pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Ui
import "Model.js" as Model
import "." as Omabump

// One line per app: mark, name, version. A second dim line only for an
// exception. The row's action shows only while it holds the cursor, in
// place of the version, and the second line then shows the newer one
// alone: the installed one and the exception it covers are in the
// row's card. A row is as tall as its
// buttons, so its height stays as the cursor moves.
CursorSurface {
  id: appRow
  property Omabump.PanelLook look: null
  // The row: its view, as the checker wrote it, with its pkg.
  property var app: null
  // The row's place in the panel's cursor order (Model.panelLayout's rows).
  property int rowIndex: 0
  // The panel's cursor: whether it shows, and the row it is on.
  property bool cursorActive: false
  property int cursorIndex: 0
  // A key moved the cursor last, not the pointer (Panel.qml's keyCursor).
  property bool keyCursor: false
  property bool settingsOpen: false
  // The panel's PointerGate: a hover moves the cursor only when the
  // pointer moved.
  property Omabump.PointerGate pointerGate: null
  // Where the panel's card is, for this row's card (RowCard's frame).
  property var cardFrame: null
  // The settings, as Main.qml reads them.
  property bool buildAhead: false
  property var mutedApps: []
  property var skippedVersions: ({})
  // The panel's notes by pkg (Panel.qml's actionNotes), and the row whose
  // Build now was explained last.
  property var actionNotes: ({})
  property string buildExplained: ""

  // The pointer moved onto the row: the cursor goes to it.
  signal pointed()
  // The pointer is on one of the row's buttons: the pointer, not a key,
  // has the cursor now.
  signal buttonHovered()
  // A button was pressed: update, build, switch, rollback, notes, skip or mute.
  signal actionRequested(string action)

  readonly property bool hasUpdate: !!app && app.newer !== ""
  readonly property bool updatable: Model.updatable(app)
  readonly property bool switchable: Model.switchable(app)
  readonly property string buildStep: Model.buildStep(app, buildAhead, buildExplained)
  readonly property bool hasNotes: Model.notesUrl(app) !== ""
  readonly property bool rollbackable: Model.rollbackable(app)
  // The text buttons the row shows: Update, Build now, Switch.
  readonly property int textButtons: !showAction ? 0
    : (updatable ? 1 : 0) + (buildStep !== "" ? 1 : 0) + (switchable ? 1 : 0)
  readonly property bool showAction: hasCursor && (updatable || switchable || buildStep !== "")
  readonly property bool muted: Model.isMuted(mutedApps, app)
  readonly property bool quiet: Model.isQuiet(mutedApps, skippedVersions, app)
  readonly property bool skipped: Model.isSkipped(skippedVersions, app)
  readonly property var actionNote: app ? actionNotes[app.pkg] || null : null
  readonly property string extra: Model.extraLine(look.tr, app, actionNote)
  // While the buttons hold the right, the versions go under the name. A
  // note the last key made (what Build now does, why Skip did nothing)
  // stays there instead: it answers that key.
  readonly property bool versionsBelow: showAction && !actionNote
  // The button under the pointer, whose card shows instead of the row's.
  property string hoveredButton: ""
  function hoverButton(name, on) {
    if (on) {
      hoveredButton = name
      appRow.buttonHovered()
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
  onRollbackableChanged: hoveredButton = ""

  function iconUrl(app) {
    var path = Model.iconPath(app, appRow.look.lightSurface)
    return path !== "" ? Qt.resolvedUrl(path) : ""
  }

  hasCursor: cursorActive && cursorIndex === rowIndex
  foreground: look.foreground
  clip: true
  // Room for two lines on every row, so the versions moving under the
  // name do not make it taller. Full-width action notes grow below cleanly.
  implicitHeight: Math.max(rowStack.implicitHeight, updateButton.implicitHeight, look.twoLineHeight) + Style.spacing.rowPaddingX

  // Update, Build now and Switch: a bordered word. Their cards are the
  // row's (RowCard), not their own tooltips.
  component TextButton: Button {
    id: textButton
    property string action: ""
    Layout.alignment: Qt.AlignVCenter
    bordered: true
    fontFamily: appRow.look.fontFamily
    fontSize: Style.font.bodySmall
    onHovered: function(on) { appRow.hoverButton(textButton.action, on) }
    onClicked: appRow.actionRequested(textButton.action)
  }

  // Rollback, Release notes, Skip and Mute: an icon.
  component IconButton: PanelActionButton {
    id: iconButton
    property string action: ""
    Layout.alignment: Qt.AlignVCenter
    fontFamily: appRow.look.fontFamily
    onHovered: function(on) { appRow.hoverButton(iconButton.action, on) }
    onClicked: appRow.actionRequested(iconButton.action)
  }

  MouseArea {
    id: rowMouse
    anchors.fill: parent
    hoverEnabled: true
    // Left-click / touch tap selects the row so touch users can reveal and
    // tap its action buttons without pointer hover; buttons sit above in z-order.
    acceptedButtons: Qt.LeftButton
    onPositionChanged: function(mouse) {
      if (!appRow.pointerGate.moved(rowMouse, mouse.x, mouse.y)) return
      appRow.pointed()
    }
    onClicked: appRow.pointed()
  }

  // The card of the cursor's row (hovered or moved to by keyboard): never
  // shown for a non-cursor row under a still pointer, so its "Enter: Update"
  // line always matches the row Enter will actually act on.
  Omabump.RowCard {
    id: rowTip
    look: appRow.look
    row: appRow
    frame: appRow.cardFrame
    hot: appRow.hoveredButton !== ""
      || (appRow.hasCursor && !appRow.settingsOpen && (appRow.keyCursor || rowMouse.containsMouse))
    // Worded only while it may show.
    cardNow: {
      if (!rowTip.hot) return null
      return Model.card(appRow.look.tr, appRow.app, appRow.hoveredButton, appRow.mutedApps, appRow.skippedVersions,
        appRow.buildStep)
    }
  }

  ColumnLayout {
    id: rowStack
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: Style.space(10)
    anchors.rightMargin: Style.space(8)
    spacing: Style.space(4)

    RowLayout {
      Layout.fillWidth: true
      spacing: appRow.showAction ? Style.space(6) : Style.space(10)

      Item {
        Layout.alignment: Qt.AlignVCenter
        implicitWidth: Style.font.icon
        implicitHeight: Style.font.icon
        opacity: appRow.muted ? 0.55 : 1

        Image {
          id: mark
          anchors.fill: parent
          source: appRow.iconUrl(appRow.app)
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
          text: !appRow.app ? "" : appRow.app.section === "cli" ? appRow.look.cliMark
            : appRow.app.section === "plugin" ? appRow.look.glyph : appRow.look.appMark
          color: appRow.look.foreground
          font.family: appRow.look.fontFamily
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
        Layout.minimumWidth: appRow.showAction ? Style.space(44) : Style.space(96)
        Layout.alignment: Qt.AlignVCenter
        spacing: Style.space(1)

        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(6)

          TextMetrics {
            id: labelMetrics
            font: labelText.font
            text: labelText.text
          }

          Text {
            id: labelText
            textFormat: Text.PlainText
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: Math.ceil(labelMetrics.advanceWidth) + 2
            Layout.maximumWidth: Math.ceil(labelMetrics.advanceWidth) + 2
            text: appRow.app ? appRow.app.label : ""
            color: appRow.muted ? appRow.look.dim : appRow.look.foreground
            font.family: appRow.look.fontFamily
            font.pixelSize: Style.font.body
            elide: Text.ElideRight
          }

          // Kept outside the elided label so a long app name never hides the muted indicator.
          Text {
            textFormat: Text.PlainText
            visible: appRow.muted
            text: "󰖁"
            color: appRow.look.dim
            font.family: appRow.look.fontFamily
            font.pixelSize: Style.font.body
          }

          Item {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: 0
          }
        }

        Text {
          textFormat: Text.PlainText
          visible: appRow.extra !== "" && !appRow.actionNote && !appRow.versionsBelow
          Layout.fillWidth: true
          text: appRow.extra
          color: appRow.look.dim
          font.family: appRow.look.fontFamily
          font.pixelSize: Style.font.caption
          wrapMode: Text.NoWrap
          maximumLineCount: 1
          elide: Text.ElideRight
        }

        Omabump.RowVersions {
          visible: appRow.versionsBelow
          Layout.fillWidth: true
          look: appRow.look
          app: appRow.app
          newestOnly: true
          quiet: appRow.quiet
          skipped: appRow.skipped
        }
      }

      Omabump.RowVersions {
        visible: !appRow.showAction
        Layout.fillWidth: false
        Layout.minimumWidth: 0
        Layout.maximumWidth: Math.max(Style.space(64), appRow.width - Style.font.icon - Style.space(140))
        Layout.alignment: Qt.AlignVCenter
        look: appRow.look
        app: appRow.app
        quiet: appRow.quiet
        skipped: appRow.skipped
      }

      TextButton {
        id: updateButton
        visible: appRow.showAction && appRow.updatable
        action: "update"
        text: appRow.look.t("row.update")
        foreground: appRow.look.urgent
      }

      // Build now: secondary to Update, in the warning tone.
      TextButton {
        visible: appRow.showAction && appRow.buildStep !== ""
        action: "build"
        text: Model.buildButtonText(appRow.look.tr, appRow.buildStep)
        foreground: appRow.look.warning
      }

      TextButton {
        visible: appRow.showAction && appRow.switchable
        action: "switch"
        text: appRow.look.t("row.switch")
        foreground: appRow.look.foreground
      }

      // Roll back to the previous signed package cached in pacman's CacheDir.
      // Shown only when no Update/Build/Switch button occupies the row so the
      // label stays readable; u and the row's card still offer it on update rows.
      IconButton {
        visible: appRow.hasCursor && appRow.rollbackable && appRow.textButtons === 0
        action: "rollback"
        iconText: "󰕌"
        foreground: appRow.look.dim
      }

      // The release notes of the newer version, in the browser. Not beside
      // two of Update, Build now and Switch, which leave the name no room:
      // n and the row's card have them there.
      IconButton {
        visible: appRow.hasCursor && appRow.hasNotes && appRow.textButtons < 2
        action: "notes"
        iconText: "󰧮"
        foreground: appRow.look.dim
      }

      IconButton {
        visible: appRow.hasCursor && appRow.hasUpdate
        action: "skip"
        iconText: "󰒭"
        bordered: appRow.skipped
        foreground: appRow.skipped ? appRow.look.foreground : appRow.look.dim
      }

      IconButton {
        visible: appRow.hasCursor
        action: "mute"
        iconText: "󰖁"
        bordered: appRow.muted
        foreground: appRow.muted ? appRow.look.foreground : appRow.look.dim
      }
    }

    // Full-width action note (e.g. Build now unsigned-recipe warning, skip
    // refused, browser open failed) so narrow columns next to action buttons
    // never truncate away the warning.
    Text {
      textFormat: Text.PlainText
      visible: !!appRow.actionNote && appRow.extra !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.font.icon + (appRow.showAction ? Style.space(6) : Style.space(10))
      text: appRow.extra
      color: appRow.look.dim
      font.family: appRow.look.fontFamily
      font.pixelSize: Style.font.caption
      wrapMode: Text.WordWrap
    }
  }
}
