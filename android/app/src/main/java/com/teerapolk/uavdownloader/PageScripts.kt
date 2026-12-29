package com.teerapolk.uavdownloader

import org.json.JSONObject

/** The small scripts the app runs in the page. They only use ids from web/static/index.html
 *  (tests/test_android_app.py checks that those ids still exist). */
object PageScripts {
  /** Remember blobs the page makes (the History CSV): a blob: URL cannot be handed to a downloader. */
  val HOOK_BLOBS = """
    (function () {
      if (window.__uavBlobs) return;
      var make = URL.createObjectURL, blobs = window.__uavBlobs = {};
      URL.createObjectURL = function (b) {
        var u = make.call(URL, b);
        if (b instanceof Blob && b.size < 20000000) {
          blobs[u] = null;
          b.text().then(function (t) { blobs[u] = t; });
          setTimeout(function () { delete blobs[u]; }, 60000);
        }
        return u;
      };
    })();
  """.trimIndent()

  /** The remembered text, or null while it is still being read. */
  fun takeBlob(url: String) = "(window.__uavBlobs || {})[${JSONObject.quote(url)}] ?? null"

  /** Puts shared links in the Downloads box. Nothing is queued until the user taps the button. */
  fun addLinks(links: List<String>) = """
    (function (add) {
      var box = document.getElementById('urls'), tab = document.getElementById('tab-downloads');
      if (!box || !tab) return 'missing';
      var have = box.value.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
      var fresh = add.split('\n').filter(function (s) { return have.indexOf(s) < 0; });
      if (fresh.length) {
        box.value = have.concat(fresh).join('\n');
        box.dispatchEvent(new Event('input', { bubbles: true }));
      }
      tab.click();
      return fresh.length ? 'added' : 'same';
    })(${JSONObject.quote(links.joinToString("\n"))});
  """.trimIndent()

  /** One step back inside the page; 'none' when there is nothing left to close. */
  val BACK = """
    (function () {
      var id = function (n) { return document.getElementById(n); };
      var shown = function (n) { return n && !n.hidden && n.getClientRects().length > 0; };
      var dialogs = document.querySelectorAll('dialog[open]');
      if (dialogs.length) {
        var d = dialogs[dialogs.length - 1];
        if (d.dispatchEvent(new Event('cancel', { cancelable: true }))) d.close();
        return 'closed';
      }
      var menu = document.querySelector('.row-more[open]');
      if (menu) { menu.open = false; return 'closed'; }
      var players = ['lib-player', 'fm-player'];
      for (var i = 0; i < players.length; i++) {
        if (shown(id(players[i]))) { id(players[i] + '-close').click(); return 'closed'; }
      }
      var studio = id('lib-studio'), close = shown(studio) && studio.querySelector('[aria-label="Close Studio"]');
      if (close) { close.click(); return 'closed'; }
      var home = id('tab-downloads');
      if (shown(home) && !home.classList.contains('active')) { home.click(); return 'closed'; }
      return 'none';
    })();
  """.trimIndent()

  /** Is the video in fullscreen wider than tall? null while the page is still entering fullscreen. */
  const val FULLSCREEN_IS_WIDE =
    "(function(){var v=document.fullscreenElement;return v&&v.videoWidth?v.videoWidth>v.videoHeight:null;})()"
}
