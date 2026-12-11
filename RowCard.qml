pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model
import "." as Omabump

// A row's card beside the panel: the row's or one of its buttons'
// (Model.card). The shell's own tooltip,
// a popup the panel's window (the whole screen) draws above everything,
// so it can sit outside the panel's card: Model.cardPlace puts it beside
// the card, level with the row, else below the row. card is kept while
// hot is false, so the card does not empty as it fades out.
PanelToolTip {
  id: tip
  property Omabump.PanelLook look: null
  property Item row: null
  property bool hot: false
  property var card: null
  Binding on card {
    when: tip.hot
    value: tip.cardNow
    restoreMode: Binding.RestoreNone
  }
  property var cardNow: null
  // Where the panel's card is (Panel.qml's cardFrame): item, the card's
  // content; inset, its padding and border out from the content;
  // screenWidth, the panel's window, which covers the screen; follows,
  // what the place depends on beyond those (the rows' scroll, the card's
  // origin and width), unread here.
  property var frame: null
  readonly property var versions: tip.card && tip.card.versions ? tip.card.versions : []
  readonly property var lines: tip.card && tip.card.lines ? tip.card.lines : []

  readonly property color ink: Commons.Color.tooltip ? Commons.Color.tooltip.text : tip.look.foreground
  readonly property color paper: Commons.Color.tooltip ? Commons.Color.tooltip.background : tip.look.surface
  function _rgba(c) { return Qt.rgba(c.r, c.g, c.b, 1) }
  readonly property color faint: _rgba(Model.dimColor(tip.ink, tip.paper, 4.5))
  readonly property color cardUrgent: _rgba(Model.ensureContrast(tip.look.urgent, tip.paper, 4.5))
  readonly property color cardWarning: _rgba(Model.ensureContrast(tip.look.warning, tip.paper, 4.5))
  readonly property real padX: Style.space(12)
  readonly property real padY: Style.space(8)
  readonly property real gutter: Style.space(12)

  function tone(name) {
    return name === "urgent" ? tip.cardUrgent : name === "warning" ? tip.cardWarning : name === "dim" ? tip.faint : tip.ink
  }
  // A version, and what it is when it is something (stale, skipped).
  function valueText(v) { return v.value + (v.tag !== "" ? "  · " + v.tag : "") }
  function widest(list, field, metrics) {
    var w = 0
    for (var i = 0; i < list.length; i++) if (list[i][field] !== "") w = Math.max(w, metrics.advanceWidth(list[i][field]))
    return Math.ceil(w)
  }
  // Where the card goes (Model.cardPlace), relative to the row item:
  // natural is how wide its text wants it. The panel's window covers the
  // screen, so window pixels are the screen's.
  function placeFor(item, natural, frame) {
    var content = frame.item.mapToItem(null, 0, 0)
    var at = item.mapToItem(null, 0, 0)
    var place = Model.cardPlace({
      screenWidth: frame.screenWidth, margin: Style.space(6), gap: Style.space(8),
      cardLeft: content.x - frame.inset, cardRight: content.x + frame.item.width + frame.inset,
      contentLeft: content.x, contentRight: content.x + frame.item.width,
      rowTop: at.y, rowBottom: at.y + item.height,
      natural: natural, maxWidth: tip.look.cardMaxWidth, minWidth: tip.look.cardMinWidth
    })
    return { side: place.side, x: place.x - at.x, y: place.y - at.y, width: place.width }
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
  // into view) or the panel's card moves or resizes: frame changes then.
  readonly property var place: tip.hot && tip.row && tip.frame && isFinite(tip.natural)
    ? tip.placeFor(tip.row, tip.natural, tip.frame) : null
  Binding on x { when: tip.place !== null; value: tip.place ? tip.place.x : 0; restoreMode: Binding.RestoreNone }
  Binding on y { when: tip.place !== null; value: tip.place ? tip.place.y : 0; restoreMode: Binding.RestoreNone }
  Binding on width { when: tip.place !== null; value: tip.place ? tip.place.width : 0; restoreMode: Binding.RestoreNone }
  readonly property real inner: tip.width - tip.padX * 2

  visible: tip.hot && tip.card !== null && tip.lines.length + tip.versions.length > 0
  fontFamily: tip.look.fontFamily
  // Kept on screen: a tall card by a low row moves up.
  margins: Style.space(6)

  FontMetrics { id: textMetrics; font.family: tip.look.fontFamily; font.pixelSize: Style.font.bodySmall }
  FontMetrics { id: keyMetrics; font.family: tip.look.fontFamily; font.pixelSize: Style.font.bodySmall; font.bold: true }
  FontMetrics { id: titleMetrics; font.family: tip.look.fontFamily; font.pixelSize: Style.font.body; font.bold: true }

  contentItem: Column {
    // The popup is not the panel's child: it mirrors on its own.
    LayoutMirroring.enabled: tip.look.rightToLeft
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
        font.family: tip.look.fontFamily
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
        font.family: tip.look.fontFamily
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
          id: versionLine
          required property var modelData
          spacing: tip.gutter
          Text {
            textFormat: Text.PlainText
            width: tip.labelWidth
            text: versionLine.modelData.label
            color: tip.faint
            font.family: tip.look.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
          Text {
            textFormat: Text.PlainText
            width: tip.inner - tip.labelWidth - tip.gutter
            text: tip.valueText(versionLine.modelData)
            color: tip.tone(versionLine.modelData.tone)
            font.family: tip.look.fontFamily
            font.pixelSize: Style.font.bodySmall
            font.bold: versionLine.modelData.tone === "urgent"
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
          }
        }
      }
    }

    // The note and what the keys do: a key, then the sentence.
    Repeater {
      model: tip.lines
      Row {
        id: keyLine
        required property var modelData
        spacing: keyLine.modelData.key !== "" ? tip.gutter : 0
        Text {
          textFormat: Text.PlainText
          visible: keyLine.modelData.key !== ""
          width: tip.keyWidth
          text: keyLine.modelData.key
          color: tip.ink
          font.family: tip.look.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
        }
        Text {
          textFormat: Text.PlainText
          width: tip.inner - (keyLine.modelData.key !== "" ? tip.keyWidth + tip.gutter : 0)
          text: keyLine.modelData.text
          color: tip.ink
          font.family: tip.look.fontFamily
          font.pixelSize: Style.font.bodySmall
          wrapMode: Text.WordWrap
        }
      }
    }
  }
}
