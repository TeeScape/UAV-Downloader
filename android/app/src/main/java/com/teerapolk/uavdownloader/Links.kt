package com.teerapolk.uavdownloader

import java.net.URI

/** Plain string helpers, kept free of Android classes so they can be unit tested. */
object Links {
  /** Same scheme, host and port as the site. */
  fun sameSite(url: String?, site: String): Boolean {
    val a = parse(url) ?: return false
    val b = parse(site) ?: return false
    return a.userInfo == null && a.scheme.equals(b.scheme, true) && a.host.equals(b.host, true) && port(a) == port(b)
  }

  /** The web links in a shared text ("Title https://…"), in order, without repeats. */
  fun inText(text: String?): List<String> =
    URL.findAll(text.orEmpty()).map { it.value.trimEnd('.', ',', ';', ':', '!', '"', '\'', ')', ']', '>', '”', '’') }
      .filter { parse(it) != null }.distinct().take(MAX_LINKS).toList()

  /** A name that is safe inside the Download folder. */
  fun safeName(raw: String): String {
    val name = raw.substringAfterLast('/').substringAfterLast('\\')
      .replace(Regex("""[\u0000-\u001f\u007f"*:<>?|]"""), "_").trim().trimStart('.').ifEmpty { "uav-download" }
    val ext = name.substringAfterLast('.', "").takeIf { it.length in 1..11 }?.let { ".$it" } ?: ""
    var base = name.removeSuffix(ext)
    while ((base + ext).toByteArray().size > 240) base = base.dropLast(if (base.last().isLowSurrogate()) 2 else 1)
    return base + ext
  }

  /** The name in `Content-Disposition: attachment; filename*=UTF-8''…`, which is what the server sends. */
  fun nameFrom(contentDisposition: String?): String? {
    val raw = Regex("""filename\*\s*=\s*UTF-8''([^;]+)""", RegexOption.IGNORE_CASE)
      .find(contentDisposition.orEmpty())?.groupValues?.get(1)?.trim() ?: return null
    return runCatching { java.net.URLDecoder.decode(raw.replace("+", "%2B"), "UTF-8") }.getOrNull()?.takeIf { it.isNotBlank() }
  }

  private const val MAX_LINKS = 100 // the form's own limit
  private val URL = Regex("""https?://[^\s<>"]+""", RegexOption.IGNORE_CASE)
  private fun parse(url: String?): URI? =
    runCatching { URI(url!!.trim()) }.getOrNull()?.takeIf { !it.host.isNullOrEmpty() }
  private fun port(u: URI) = if (u.port != -1) u.port else if (u.scheme.equals("https", true)) 443 else 80
}
