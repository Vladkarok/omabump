import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// What the panel's parts draw and word their text with: the theme's
// colours and font as the bar has them, the marks, the language, and the
// sizes they share. Panel.qml makes one and hands it to each part as look.
QtObject {
  id: look

  // The bar's plugin facade, or null before the bar sets it.
  property var bar: null
  // The translator (Translator.qml's tr) and whether its language reads
  // right to left.
  property var tr: null
  property bool rightToLeft: false

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color _rawUrgent: bar ? bar.urgent : Commons.Color.urgent
  // A release only the vendor has: a caution short of urgent.
  // A shell before the warning role (Omarchy's Color.qml of mid-November
  // 2026 and earlier) has none, and an undefined colour paints black: its
  // own default for the role then.
  readonly property color _rawWarning: Commons.Color.warning !== undefined ? Commons.Color.warning : "#c4a35a"
  readonly property color surface: Commons.Color.popups.background
  readonly property bool lightSurface: Model.luminance(surface) >= 0.5
  // Cursor rows paint an ~8% hover tint over surface: enforcing WCAG AA
  // (4.5:1) against that tinted cursor surface guarantees readability both
  // at rest and under the cursor on every light and dark theme.
  readonly property var _cursorBg: Model.mixRgb(surface, foreground, 0.08)
  function _rgba(c) { return Qt.rgba(c.r, c.g, c.b, 1) }
  // Raw theme roles for the bar icon (drawn on the bar, not the popup).
  readonly property color barUrgent: _rawUrgent
  readonly property color barWarning: _rawWarning
  readonly property color urgent: _rgba(Model.ensureContrast(_rawUrgent, _cursorBg, 4.5))
  readonly property color warning: _rgba(Model.ensureContrast(_rawWarning, _cursorBg, 4.5))
  // Part way from the foreground to the card's background, raised to meet
  // WCAG AA (4.5:1) on light and low-contrast themes too. Flattened rather
  // than Util.alpha(foreground, …): buttons that take dim as their
  // foreground replace its alpha.
  readonly property color dim: _rgba(Model.dimColor(foreground, _cursorBg, 4.5))
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property string glyph: ""
  // A row without a logo: a terminal for a CLI tool, a window for an app,
  // Omabump's own mark for its row.
  readonly property string cliMark: ""
  readonly property string appMark: "󰣆"
  // A glyph that points from the installed version to the newer one: the
  // other way round in a right-to-left language.
  readonly property string forwardGlyph: rightToLeft ? "←" : "→"

  // The cards beside the panel (RowCard) are at most cardMaxWidth wide,
  // so their text wraps; beside a panel with less room than they want,
  // at least cardMinWidth, else they go below the row.
  readonly property real cardMaxWidth: Style.space(340)
  readonly property real cardMinWidth: Style.space(220)

  // A row's name and its second line, one above the other (AppRow).
  readonly property real twoLineHeight: Math.ceil(nameMetrics.height) + Math.ceil(lineMetrics.height) + Style.space(1)
  readonly property FontMetrics nameMetrics: FontMetrics { font.family: look.fontFamily; font.pixelSize: Style.font.body }
  readonly property FontMetrics lineMetrics: FontMetrics { font.family: look.fontFamily; font.pixelSize: Style.font.caption }

  // A catalog string, filled (Model.say / Model.sayCount). A binding that calls
  // it reads tr through it, and so words its text again when the language changes.
  function t(key, args) { return Model.say(look.tr, key, args) }
  function tCount(key, n) { return Model.sayCount(look.tr, key, n) }
}
