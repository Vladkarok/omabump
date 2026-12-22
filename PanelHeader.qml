pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import "Model.js" as Model
import "." as Omabump

// The panel's head, which stays put while the rows scroll: the hero with
// the state line and the Refresh and settings buttons, why the check
// failed or is not fresh, then a separator.
Column {
  id: header
  property Omabump.PanelLook look: null
  // The hero's state line (Model.heroMeta).
  property string meta: ""
  // PanelHero keeps the state to one line and cuts what does not fit
  // beside the buttons (two counts in Ukrainian or Russian, or with what
  // is muted): such a state wraps under the title instead. The widths are
  // PanelHero's: the icon, the title's inset from it, the buttons.
  property real iconWidth: 0
  property real buttonsWidth: 0
  readonly property real titleInset: iconWidth
    + (typeof Style.heroTitleInset === "function" ? Style.heroTitleInset(iconWidth) : Style.space(14))
  readonly property bool metaFits: Math.ceil(metaMetrics.advanceWidth) + 2
    <= width - titleInset - buttonsWidth - Style.space(12)
  // The hero icon's colour: the bar icon's while it signals something.
  property color glyphColor: "transparent"
  property bool settingsOpen: false
  property bool checking: false
  // "checked 3 min ago" (Model.checkedText), for Refresh's tooltip.
  property string checkedText: ""
  // Why the hero says Check failed, or that the result is not fresh.
  property string note: ""
  // Count of non-quiet updatable apps eligible for Update all (Model.updateAllShown).
  property int updateAllCount: 0

  signal refreshClicked()
  signal settingsClicked()
  signal updateAllClicked()

  spacing: Style.space(12)

  // The header buttons sit at the card's right edge, and a centred
  // tooltip would run past it (and off a screen the panel hugs), so these
  // keep their tooltip's right edge on the button instead of using
  // PanelActionButton's own.
  component HeaderButton: PanelActionButton {
    id: headerButton
    property bool hot: false
    property string tipText: ""
    foreground: header.look.foreground
    fontFamily: header.look.fontFamily
    onHovered: function(isHovered) { headerButton.hot = isHovered }

    PanelToolTip {
      visible: headerButton.hot
      text: headerButton.tipText
      fontFamily: header.look.fontFamily
      // Wraps past the cards' width.
      width: Math.min(implicitWidth, header.look.cardMaxWidth)
      // The edge the button sits on: the left one, mirrored.
      x: headerButton.LayoutMirroring.enabled ? 0 : headerButton.width - width
    }
  }

  TextMetrics {
    id: metaMetrics
    font: wrappedMeta.font
    text: wrappedMeta.text
  }

  // An Item, not a Column: its height is right before a layout pass, which
  // Panel.qml's ensureCursorVisible counts on.
  Item {
    width: parent.width
    implicitHeight: hero.implicitHeight + (wrappedMeta.visible ? Style.space(2) + wrappedMeta.implicitHeight : 0)

    PanelHero {
      id: hero
      width: parent.width
      title: "Omabump"
      meta: header.metaFits ? header.meta : ""
      foreground: header.look.foreground
      fontFamily: header.look.fontFamily

      trailingControl: Component {
        Row {
          spacing: Style.spacing.xs
          onImplicitWidthChanged: header.buttonsWidth = implicitWidth
          Component.onCompleted: header.buttonsWidth = implicitWidth

          HeaderButton {
            visible: !header.settingsOpen
            enabled: !header.checking
            iconText: "󰑐"
            tipText: header.look.t("panel.refreshTip", [header.checkedText])
            onClicked: header.refreshClicked()
          }

          HeaderButton {
            iconText: "󰒓"
            bordered: header.settingsOpen
            tipText: header.look.t(header.settingsOpen ? "panel.backTip" : "panel.settingsTip")
            onClicked: header.settingsClicked()
          }
        }
      }

      iconComponent: Component {
        Text {
          textFormat: Text.PlainText
          text: header.look.glyph
          color: header.glyphColor
          font.family: header.look.fontFamily
          font.pixelSize: Style.font.display
          onImplicitWidthChanged: header.iconWidth = implicitWidth
          Component.onCompleted: header.iconWidth = implicitWidth
        }
      }
    }

    // The state PanelHero would cut, in its lettering, from the title's edge.
    Text {
      id: wrappedMeta
      textFormat: Text.PlainText
      visible: !header.metaFits
      anchors.top: hero.bottom
      anchors.topMargin: Style.space(2)
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.leftMargin: header.titleInset
      horizontalAlignment: Text.AlignLeft
      text: header.meta.toUpperCase()
      color: header.look.dim
      font.family: header.look.fontFamily
      font.pixelSize: Style.font.caption
      font.bold: true
      font.letterSpacing: 1.2
      wrapMode: Text.WordWrap
    }
  }

  Text {
    id: headerNote
    textFormat: Text.PlainText
    visible: !header.settingsOpen && text !== ""
    width: parent.width
    text: header.note
    color: header.look.dim
    font.family: header.look.fontFamily
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
    maximumLineCount: 2
    elide: Text.ElideRight

    HoverHandler { id: noteHover }

    PanelToolTip {
      visible: noteHover.hovered && headerNote.truncated
      text: header.note
      fontFamily: header.look.fontFamily
      width: Math.min(implicitWidth, header.look.cardMaxWidth)
    }
  }

  Button {
    id: updateAllButton
    property bool tipHot: false
    visible: !header.settingsOpen && Model.updateAllShown(header.updateAllCount)
    enabled: !header.checking
    opacity: enabled ? 1 : 0.5
    width: parent.width
    bordered: true
    text: header.look.t("panel.updateAll", [header.look.tr.num(header.updateAllCount)])
    foreground: header.look.urgent
    fontFamily: header.look.fontFamily
    fontSize: Style.font.bodySmall
    onHovered: function(isHovered) { updateAllButton.tipHot = isHovered }
    onVisibleChanged: if (!visible) tipHot = false
    onClicked: header.updateAllClicked()

    PanelToolTip {
      visible: updateAllButton.visible && updateAllButton.tipHot
      text: header.look.tCount("panel.updateAllTip", header.updateAllCount)
      fontFamily: header.look.fontFamily
      width: Math.min(implicitWidth, header.look.cardMaxWidth)
    }
  }

  PanelSeparator { foreground: header.look.foreground }
}
