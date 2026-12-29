package com.teerapolk.uavdownloader

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LinksTest {
  private val site = "https://uav.teerapol-k.com"

  @Test fun onlyTheSiteItselfStaysInTheApp() {
    assertTrue(Links.sameSite("https://uav.teerapol-k.com/", site))
    assertTrue(Links.sameSite("https://UAV.teerapol-k.com:443/api/dl/abc", site))
    for (other in listOf(
      "http://uav.teerapol-k.com/", "https://uav.teerapol-k.com:8443/", "https://teerapol-k.com/",
      "https://uav.teerapol-k.com.evil.example/", "https://uav.teerapol-k.com@evil.example/",
      "javascript:alert(1)", "file:///etc/hosts", "", null,
    )) assertFalse("$other", Links.sameSite(other, site))
  }

  @Test fun linksAreTakenOutOfSharedText() {
    assertEquals(listOf("https://jable.tv/videos/abc-123/"), Links.inText("Nice one\nhttps://jable.tv/videos/abc-123/"))
    assertEquals(listOf("https://a.example/v?x=1", "https://b.example/2"),
      Links.inText("(https://a.example/v?x=1), https://b.example/2. https://a.example/v?x=1"))
    assertEquals(emptyList<String>(), Links.inText("no link here"))
    assertEquals(emptyList<String>(), Links.inText(null))
  }

  @Test fun fileNamesAreSafe() {
    assertEquals("a_b.mp4", Links.safeName("../../x/a:b.mp4"))
    assertEquals("uav-download", Links.safeName("..."))
    val long = Links.safeName("ก".repeat(200) + ".mp4")
    assertTrue(long.toByteArray().size <= 240 && long.endsWith(".mp4"))
    assertTrue(Links.safeName("😀".repeat(100) + ".mp4").toByteArray().size <= 240)
  }

  @Test fun serverFileNameIsDecoded() {
    assertEquals("ไทย a+b.mp4", Links.nameFrom("attachment; filename*=UTF-8''%E0%B9%84%E0%B8%97%E0%B8%A2%20a+b.mp4"))
    assertEquals(null, Links.nameFrom("attachment"))
    assertEquals(null, Links.nameFrom(null))
  }
}
