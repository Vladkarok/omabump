//@ pragma UseQApplication
import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import "Commons/Plural.js" as Plural
import "plugin/Model.js" as Model
import "plugin" as Omabump

// The panel's header and footer drawn by Omarchy's own shell
// (qs.Commons, qs.Ui), offscreen, in every language of i18n/: what of their
// text is cut. tests/panel.sh runs it in a directory with the shell's
// Commons and Ui and the plugin beside it, and reads what it prints: one
// "CUT" line per text cut, then "DRAWN <count>". With OMABUMP_SHOTS set, a
// picture of each case goes there.
ShellRoot {
  id: root
  readonly property string plugin: Quickshell.shellDir + "/plugin"
  readonly property string shots: Quickshell.env("OMABUMP_SHOTS") || ""
  // The room KeyboardPanel's card leaves of the 380 Panel.qml asks for, and
  // that of a panel on a screen too narrow for it.
  readonly property var widths: [Style.space(380) - 2 * (Style.spacing.panelPadding + 2), Style.space(280)]
  property var cases: []
  property int at: 0
  property int drawn: 0

  function translator(code) {
    function strings(c) { return JSON.parse(catalogs.itemAt(["en", "uk", "ru"].indexOf(c)).text) }
    var layers = [{ strings: strings(code), plural: function(n) { return Plural.category(code, n) } }]
    if (code !== "en") layers.push({ strings: strings("en"), plural: Model.englishPlural })
    return Model.catalogTranslator(layers, String)
  }

  function summary(fields) {
    var s = { checking: false, checkFailed: false, checkedAt: "x", appCount: 9, updateCount: 0, aheadCount: 0, waitingCount: 0,
      quietCount: 0, errorCount: 0, mutedErrorCount: 0, uncheckedCount: 0, staleCount: 0, pkgsFollowing: false }
    for (var key in fields) s[key] = fields[key]
    return s
  }

  // Every row a footer can have: each set of its actions, with what mutes,
  // skips and rolls it back, with Update all and without.
  function hints(tr) {
    var out = [Model.hintText(tr, true, null, 0, [], {}, "", 0), Model.hintText(tr, false, null, 3, [], {}, "", 2)]
    var kinds = [["update"], ["update", "build"], ["build"], ["switch"], ["switch", "build"], []]
    for (var i = 0; i < kinds.length; i++)
      for (var bits = 0; bits < 8; bits++) {
        var app = { pkg: "a", latest: "2", skippable: true, newer: kinds[i].length > 0 || (bits & 1) ? "update" : "",
          actions: kinds[i], rollback: bits & 2 ? "1" : "" }
        var step = kinds[i].indexOf("build") < 0 ? "" : bits & 1 ? "enable" : "build"
        out.push(Model.hintText(tr, false, app, 3, bits & 4 ? ["a"] : [], bits & 4 ? { a: "2" } : {}, step, 2))
      }
    return out
  }

  function start() {
    var states = [{}, { updateCount: 2, aheadCount: 1 }, { updateCount: 5, aheadCount: 12 },
      { updateCount: 12, aheadCount: 11, quietCount: 12 }, { waitingCount: 5, quietCount: 2 }, { staleCount: 3 }]
    var out = []
    ;["en", "uk", "ru"].forEach(function(code) {
      var tr = root.translator(code)
      var all = root.hints(tr)
      root.widths.forEach(function(width, narrow) {
        ;[false, true].forEach(function(mirrored) {
          states.forEach(function(state, i) {
            out.push({ name: [code, narrow ? "narrow" : "full", mirrored ? "rtl" : "ltr", "state" + i].join("-"), tr: tr, width: width,
              mirrored: mirrored, hint: "", meta: Model.heroMeta(tr, root.summary(state), false, tr.t("checked.justNow")) })
          })
          all.forEach(function(hint, i) {
            out.push({ name: [code, narrow ? "narrow" : "full", mirrored ? "rtl" : "ltr", "hint" + i].join("-"), tr: tr, width: width,
              mirrored: mirrored, meta: "", hint: hint })
          })
        })
      })
    })
    root.cases = out
    next.start()
  }

  // The texts under item cut short.
  function cut(item) {
    var out = item.visible && item.truncated === true ? [item.text] : []
    for (var i = 0; i < item.children.length; i++) out = out.concat(cut(item.children[i]))
    return out
  }
  // The texts under item that show text.
  function shown(item, text) {
    var n = item.visible && item.text === text ? 1 : 0
    for (var i = 0; i < item.children.length; i++) n += shown(item.children[i], text)
    return n
  }

  Repeater {
    id: catalogs
    parent: stage
    model: ["en", "uk", "ru"]
    Item {
      required property string modelData
      readonly property string text: file.text()
      FileView { id: file; path: root.plugin + "/i18n/" + modelData + ".json"; blockLoading: true }
    }
  }

  FloatingWindow {
    implicitWidth: 440
    implicitHeight: 260
    color: Commons.Color.popups.background
    Item {
      id: stage
      anchors.fill: parent
      readonly property var now: root.cases[root.at] || ({ name: "", tr: null, width: 100, mirrored: false, meta: "", hint: "" })
      Rectangle {
        id: card
        width: column.width + 20
        height: column.height + 20
        color: Commons.Color.popups.background
        Column {
          id: column
          x: 10
          y: 10
          width: stage.now.width
          spacing: 12
          visible: stage.now.tr !== null
          LayoutMirroring.enabled: stage.now.mirrored
          LayoutMirroring.childrenInherit: true
          Omabump.PanelHeader { id: header; width: parent.width; look: words; meta: stage.now.meta; glyphColor: words.foreground }
          Omabump.PanelFooter { id: footer; width: parent.width; look: words; hint: stage.now.hint }
        }
      }
      Omabump.PanelLook { id: words; tr: stage.now.tr || Model.catalogTranslator([], String); rightToLeft: stage.now.mirrored }
    }
  }

  Timer {
    id: next
    interval: 15
    onTriggered: {
      var c = root.cases[root.at]
      var bad = root.cut(header).concat(root.cut(footer))
      if (c.meta !== "" && root.shown(header, c.meta.toUpperCase()) !== 1) bad.push("not shown once: " + c.meta)
      for (var i = 0; i < bad.length; i++) console.log("CUT " + c.name + ": " + bad[i])
      root.drawn++
      function go() {
        if (++root.at < root.cases.length) return next.start()
        root.at--
        console.log("DRAWN " + root.drawn + " of " + root.cases.length)
        Qt.quit()
      }
      if (root.shots === "") go()
      else card.grabToImage(function(image) { image.saveToFile(root.shots + "/" + c.name + ".png"); go() })
    }
  }
  Component.onCompleted: Qt.callLater(start)
}
