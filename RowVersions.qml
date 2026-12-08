import QtQuick
import QtQuick.Layouts
import qs.Commons
import "Model.js" as Model
import "." as Omabump

// The installed version, and the newer one in the colour of what it is
// (Model.latestTone), as the row shows them on the right; under the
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
  readonly property bool hasNewer: !!app && app.updateAvailable === true
  spacing: Style.spacing.sm

  Text {
    textFormat: Text.PlainText
    visible: !(versions.newestOnly && versions.hasNewer)
    Layout.fillWidth: true
    Layout.maximumWidth: implicitWidth
    text: Model.installedText(versions.look.tr, versions.app)
    color: versions.look.dim
    font.family: versions.look.fontFamily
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
    text: versions.app ? versions.look.forwardGlyph + " " + versions.app.latest : ""
    // Red and bold for a release Update installs from here, which is
    // what the header and the bar icon count; the warning colour for
    // one only the vendor has (Model.latestTone). A newer one Omabump
    // does not install (updated elsewhere, no install path) is plain.
    readonly property string tone: Model.latestTone(versions.app, versions.quiet)
    color: tone === "dim" ? versions.look.dim : tone === "urgent" ? versions.look.urgent
      : tone === "warning" ? versions.look.warning : versions.look.foreground
    font.family: versions.look.fontFamily
    font.pixelSize: Style.font.caption
    font.bold: tone === "urgent"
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
