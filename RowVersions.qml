import QtQuick
import QtQuick.Layouts
import qs.Commons
import "Model.js" as Model
import "." as Omabump

// The installed version, and the newer one the row offers
// (Model.offeredVersion) in the colour of what it is (Model.latestTone),
// as the row shows them on the right; under the
// name while the row's buttons hold the right. The installed one gives
// way first when they do not fit.
RowLayout {
  id: versions
  property Omabump.PanelLook look: null
  property var app: null
  property bool quiet: false
  property bool skipped: false
  // Under the action buttons there is no room for two long versions:
  // only the newer one then, the installed one is in the row's card.
  property bool newestOnly: false
  readonly property bool hasNewer: !!app && app.newer !== ""
  readonly property string tone: Model.latestTone(versions.app, versions.quiet)
  readonly property color latestColor: tone === "dim" ? versions.look.dim : tone === "urgent" ? versions.look.urgent
    : tone === "warning" ? versions.look.warning : versions.look.foreground
  spacing: Style.spacing.xs

  TextMetrics {
    id: installedMetrics
    font: installedText.font
    text: installedText.text
  }

  Text {
    id: installedText
    textFormat: Text.PlainText
    visible: !(versions.newestOnly && versions.hasNewer)
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    Layout.preferredWidth: Math.ceil(installedMetrics.advanceWidth) + 2
    Layout.maximumWidth: Math.ceil(installedMetrics.advanceWidth) + 2
    text: Model.installedText(versions.look.tr, versions.app)
    color: versions.look.dim
    font.family: versions.look.fontFamily
    font.pixelSize: Style.font.caption
    elide: Text.ElideRight
  }

  // Drawn as its own layout item between installed and latest so RTL mirroring
  // places it visually between the two versions instead of at the outer edge.
  Text {
    textFormat: Text.PlainText
    visible: versions.hasNewer
    text: versions.look.forwardGlyph
    color: versions.latestColor
    font.family: versions.look.fontFamily
    font.pixelSize: Style.font.caption
    font.bold: versions.tone === "urgent"
  }

  TextMetrics {
    id: latestMetrics
    font: latestText.font
    text: latestText.text
  }

  Text {
    id: latestText
    textFormat: Text.PlainText
    visible: versions.hasNewer
    Layout.fillWidth: true
    Layout.minimumWidth: versions.newestOnly ? 0 : Math.min(Math.ceil(latestMetrics.advanceWidth) + 2, Style.space(80))
    Layout.preferredWidth: Math.ceil(latestMetrics.advanceWidth) + 2
    Layout.maximumWidth: Math.ceil(latestMetrics.advanceWidth) + 2
    elide: Text.ElideRight
    text: Model.offeredVersion(versions.app)
    color: versions.latestColor
    font.family: versions.look.fontFamily
    font.pixelSize: Style.font.caption
    font.bold: versions.tone === "urgent"
  }

  Text {
    textFormat: Text.PlainText
    visible: versions.skipped
    Layout.minimumWidth: implicitWidth
    text: versions.look.t("row.skipped")
    color: versions.look.dim
    font.family: versions.look.fontFamily
    font.pixelSize: Style.font.caption
  }
}
