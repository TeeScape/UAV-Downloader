package com.teerapolk.uavdownloader

import android.annotation.SuppressLint
import android.app.DownloadManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.os.SystemClock
import android.provider.MediaStore
import android.view.View
import android.view.ViewGroup
import android.webkit.MimeTypeMap
import android.webkit.RenderProcessGoneDetail
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.core.view.isVisible
import org.json.JSONArray

/** Shows the UAV Downloader site and adds what a browser tab cannot do: take shared links,
 *  save files with the system downloader, turn for fullscreen video, and step back with Back. */
class MainActivity : ComponentActivity() {

  private lateinit var webView: WebView
  private lateinit var progress: ProgressBar
  private lateinit var errorPanel: View

  private var nightMode = 0
  private var loadFailed = false
  private var pageReady = false
  private var lastCrash = 0L
  private var sharedLinks: List<String> = emptyList()
  private var fileCallback: ValueCallback<Array<Uri>>? = null
  private var fullView: View? = null
  private var fullCallback: WebChromeClient.CustomViewCallback? = null

  private val pickFiles = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
    val callback = fileCallback
    fileCallback = null
    val data = res.data?.takeIf { res.resultCode == RESULT_OK }
    val clip = data?.clipData
    val uris = if (clip != null) (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri } else listOfNotNull(data?.data)
    callback?.onReceiveValue(uris.takeIf { it.isNotEmpty() }?.toTypedArray())
  }

  // ----------------------------------------------------------- lifecycle

  override fun onCreate(savedInstanceState: Bundle?) {
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
    setContentView(R.layout.activity_main)
    nightMode = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK
    progress = findViewById(R.id.progress)
    errorPanel = findViewById(R.id.error_panel)
    findViewById<Button>(R.id.error_retry).setOnClickListener { load() }

    ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.root)) { v, insets ->
      val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
      val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
      v.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, ime.bottom))
      WindowInsetsCompat.CONSUMED
    }
    onBackPressedDispatcher.addCallback(this, backCallback)

    createWebView()
    load()

    sharedLinks = savedInstanceState?.getStringArrayList(KEY_LINKS).orEmpty()
    // A task reopened from Recents replays its first intent: do not add that link again.
    val fromHistory = (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0
    if (savedInstanceState == null && !fromHistory) takeShare(intent)
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    setIntent(intent)
    takeShare(intent)
  }

  override fun onResume() {
    super.onResume()
    webView.onResume()
  }

  override fun onPause() {
    webView.onPause()
    super.onPause()
  }

  /** Light/dark switched: recolour in place, because a reload would lose links typed in the form. */
  override fun onConfigurationChanged(newConfig: Configuration) {
    super.onConfigurationChanged(newConfig)
    val night = newConfig.uiMode and Configuration.UI_MODE_NIGHT_MASK
    if (night == nightMode) return
    nightMode = night
    setTheme(R.style.Theme_Uav)
    enableEdgeToEdge()
    window.setBackgroundDrawableResource(R.color.frame)
    webView.setBackgroundColor(getColor(R.color.frame))
    errorPanel.setBackgroundColor(getColor(R.color.frame))
    findViewById<View>(R.id.error_card).setBackgroundResource(R.drawable.card_bg)
    findViewById<TextView>(R.id.error_title).setTextColor(getColor(R.color.text))
    findViewById<TextView>(R.id.error_body).setTextColor(getColor(R.color.text_2))
  }

  override fun onSaveInstanceState(outState: Bundle) {
    super.onSaveInstanceState(outState)
    outState.putStringArrayList(KEY_LINKS, ArrayList(sharedLinks))
  }

  override fun onDestroy() {
    exitFullscreen()
    fileCallback?.onReceiveValue(null)
    fileCallback = null
    (webView.parent as? ViewGroup)?.removeView(webView)
    webView.destroy()
    super.onDestroy()
  }

  // ------------------------------------------------------------- WebView

  @SuppressLint("SetJavaScriptEnabled")
  private fun createWebView() {
    pageReady = false
    webView = WebView(this).apply {
      setBackgroundColor(getColor(R.color.frame))
      overScrollMode = View.OVER_SCROLL_NEVER
      webViewClient = pageClient
      webChromeClient = chromeClient
      setDownloadListener { url, userAgent, disposition, mime, _ -> download(url, userAgent, disposition, mime) }
    }
    with(webView.settings) {
      javaScriptEnabled = true
      domStorageEnabled = true // the page keeps its sign-in there
      mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
      allowFileAccess = false
      allowContentAccess = false
      setGeolocationEnabled(false)
    }
    findViewById<ViewGroup>(R.id.web_holder).addView(webView, FrameLayout.LayoutParams(
      ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
  }

  private val pageClient = object : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
      val uri = request.url
      if (Links.sameSite(uri.toString(), BuildConfig.SITE)) return false
      // Other sites open in the browser; anything but a web link is not followed.
      if (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) {
        try {
          startActivity(Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (_: Exception) {
          toast(getString(R.string.no_app_for_link))
        }
      }
      return true
    }

    override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
      // loadFailed stays as it is: an HTTP error is reported before this call.
      pageReady = false
      progress.isVisible = true
    }

    override fun onPageFinished(view: WebView, url: String?) {
      progress.isVisible = false
      if (loadFailed || !Links.sameSite(url, BuildConfig.SITE)) return
      errorPanel.isVisible = false
      webView.isVisible = true
      pageReady = true
      view.evaluateJavascript(PageScripts.HOOK_BLOBS, null)
      deliverShare()
    }

    override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
      if (request.isForMainFrame) showError(getString(R.string.err_offline_title), getString(R.string.err_offline_body))
    }

    override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
      if (request.isForMainFrame) {
        showError(getString(R.string.err_http_title), getString(R.string.err_http_body, response.statusCode))
      }
    }

    override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
      if (view !== webView) return true
      exitFullscreen()
      (view.parent as? ViewGroup)?.removeView(view)
      view.destroy()
      createWebView()
      val now = SystemClock.elapsedRealtime()
      val again = lastCrash != 0L && now - lastCrash < 30_000
      lastCrash = now
      if (again) showError(getString(R.string.err_crash_title), getString(R.string.err_crash_body))
      else load()
      return true
    }
  }

  private val chromeClient = object : WebChromeClient() {
    override fun onProgressChanged(view: WebView, newProgress: Int) {
      progress.progress = newProgress
    }

    override fun onShowCustomView(view: View, callback: CustomViewCallback) {
      if (fullView != null) callback.onCustomViewHidden() else enterFullscreen(view, callback)
    }

    override fun onHideCustomView() = exitFullscreen()

    override fun onShowFileChooser(
      view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams,
    ): Boolean {
      fileCallback?.onReceiveValue(null)
      fileCallback = callback
      val mimes = mimesFor(params.acceptTypes)
      val pick = Intent(Intent.ACTION_GET_CONTENT).apply {
        addCategory(Intent.CATEGORY_OPENABLE)
        type = "*/*"
        if (mimes.isNotEmpty()) putExtra(Intent.EXTRA_MIME_TYPES, mimes.toTypedArray())
        putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
      }
      return try {
        pickFiles.launch(pick)
        true
      } catch (_: Exception) {
        fileCallback = null
        toast(getString(R.string.no_file_picker))
        false
      }
    }
  }

  /** accept=".mkv,video/…" as MIME types; an ending Android does not know is offered as a plain file. */
  private fun mimesFor(accept: Array<String>?): List<String> =
    accept.orEmpty().flatMap { it.split(',') }.map { it.trim().lowercase() }.filter { it.isNotEmpty() }.map {
      if (it.startsWith('.')) MimeTypeMap.getSingleton().getMimeTypeFromExtension(it.drop(1)) ?: "application/octet-stream" else it
    }.distinct()

  private fun showError(title: String, body: String) {
    loadFailed = true
    findViewById<TextView>(R.id.error_title).text = title
    findViewById<TextView>(R.id.error_body).text = body
    progress.isVisible = false
    webView.isVisible = false
    errorPanel.isVisible = true
  }

  /** An error stays up until the page has loaded, so a failed retry does not flash an empty page. */
  private fun load() {
    loadFailed = false
    webView.loadUrl(HOME)
  }

  // ----------------------------------------------------------- downloads

  private fun download(url: String, userAgent: String?, disposition: String?, mime: String?) {
    if (url.startsWith("blob:")) {
      saveBlob(url, 0)
      return
    }
    if (!Links.sameSite(url, BuildConfig.SITE)) return toast(getString(R.string.dl_failed))
    try {
      val name = Links.safeName(Links.nameFrom(disposition) ?: URLUtil.guessFileName(url, disposition, mime))
      val type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase())
      val request = DownloadManager.Request(Uri.parse(url)).setTitle(name)
        .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
        .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "$FOLDER/$name")
      if (type != null) request.setMimeType(type)
      if (!userAgent.isNullOrBlank()) request.addRequestHeader("User-Agent", userAgent)
      getSystemService(DownloadManager::class.java).enqueue(request)
      toast(getString(R.string.dl_started, name))
    } catch (_: Exception) {
      toast(getString(R.string.dl_failed))
    }
  }

  private fun saveBlob(url: String, tries: Int) {
    webView.evaluateJavascript(PageScripts.takeBlob(url)) { json ->
      val text = runCatching { JSONArray("[$json]").takeIf { !it.isNull(0) }?.getString(0) }.getOrNull()
      when {
        text != null -> saveText("uav-history.csv", text)
        tries < 20 -> webView.postDelayed({ saveBlob(url, tries + 1) }, 100)
        else -> toast(getString(R.string.dl_failed))
      }
    }
  }

  private fun saveText(name: String, text: String) {
    val saved = runCatching {
      val row = ContentValues().apply {
        put(MediaStore.MediaColumns.DISPLAY_NAME, name)
        put(MediaStore.MediaColumns.MIME_TYPE, "text/csv")
        put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER")
      }
      val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, row)!!
      contentResolver.openOutputStream(uri)!!.use { it.write(text.toByteArray()) }
    }.isSuccess
    toast(if (saved) getString(R.string.dl_saved, name) else getString(R.string.dl_failed))
  }

  // ------------------------------------------------------------- sharing

  private fun takeShare(intent: Intent) {
    if (intent.action != Intent.ACTION_SEND) return
    val links = Links.inText(intent.getStringExtra(Intent.EXTRA_TEXT))
    intent.action = Intent.ACTION_MAIN // used once, even if the activity is recreated
    if (links.isEmpty()) return toast(getString(R.string.share_none))
    sharedLinks = (sharedLinks + links).distinct()
    if (pageReady) deliverShare()
  }

  private fun deliverShare() {
    if (sharedLinks.isEmpty()) return
    val links = sharedLinks
    sharedLinks = emptyList()
    exitFullscreen()
    webView.evaluateJavascript(PageScripts.addLinks(links)) { result ->
      when (result) {
        "\"added\"" -> toast(getString(R.string.share_added))
        "\"same\"" -> toast(getString(R.string.share_dup))
        else -> toast(getString(R.string.share_none))
      }
    }
  }

  // ------------------------------------------------------ back, fullscreen

  private val backCallback = object : OnBackPressedCallback(true) {
    override fun handleOnBackPressed() {
      if (fullView != null) return exitFullscreen()
      if (!pageReady || errorPanel.isVisible) {
        moveTaskToBack(true)
        return
      }
      webView.evaluateJavascript(PageScripts.BACK) { if (it != "\"closed\"") moveTaskToBack(true) }
    }
  }

  private fun enterFullscreen(view: View, callback: WebChromeClient.CustomViewCallback) {
    fullView = view
    fullCallback = callback
    view.setBackgroundColor(Color.BLACK)
    (window.decorView as ViewGroup).addView(view, FrameLayout.LayoutParams(
      ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    WindowCompat.getInsetsController(window, window.decorView).apply {
      systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
      hide(WindowInsetsCompat.Type.systemBars())
    }
    if (resources.configuration.orientation == Configuration.ORIENTATION_PORTRAIT) turnForWideVideo(view, 0)
  }

  private fun turnForWideVideo(view: View, tries: Int) {
    if (fullView !== view) return
    webView.evaluateJavascript(PageScripts.FULLSCREEN_IS_WIDE) {
      when {
        fullView !== view -> Unit
        it == "true" -> requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        it == "null" && tries < 20 -> view.postDelayed({ turnForWideVideo(view, tries + 1) }, 100)
      }
    }
  }

  private fun exitFullscreen() {
    val view = fullView ?: return
    val callback = fullCallback
    fullView = null
    fullCallback = null
    (view.parent as? ViewGroup)?.removeView(view)
    WindowCompat.getInsetsController(window, window.decorView).show(WindowInsetsCompat.Type.systemBars())
    requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
    runCatching { callback?.onCustomViewHidden() }
  }

  private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

  private companion object {
    const val HOME = BuildConfig.SITE + "/"
    const val KEY_LINKS = "links"
    const val FOLDER = "UAV"
  }
}
