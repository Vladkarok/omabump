import QtQuick
import qs.Commons
import "Model.js" as Model
import "." as Omabump

// The panel's foot, which stays put while the rows scroll: what the keys
// do (Model.hintText), and that omarchy-pkgs follows master when it does
// (Model.followingText).
Column {
  id: footer
  property Omabump.PanelLook look: null
  property string hint: ""
  property string following: ""

  Text {
    textFormat: Text.PlainText
    width: parent.width
    text: Model.hintWrapped(footer.hint)
    color: footer.look.dim
    font.family: footer.look.fontFamily
    font.pixelSize: Style.font.caption
    horizontalAlignment: Text.AlignHCenter
    wrapMode: Text.WordWrap
    maximumLineCount: 3
    elide: Text.ElideRight
  }

  Text {
    textFormat: Text.PlainText
    visible: text !== ""
    width: parent.width
    text: footer.following
    color: footer.look.dim
    font.family: footer.look.fontFamily
    font.pixelSize: Style.font.caption
    horizontalAlignment: Text.AlignHCenter
    wrapMode: Text.WordWrap
    maximumLineCount: 3
    elide: Text.ElideRight
  }
}
