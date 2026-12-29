import java.util.Properties

plugins {
  alias(libs.plugins.android.application)
}

// Signing secrets live outside the repo: ~/.android/uavdownloader/keystore.properties
// (storeFile, storePassword, keyAlias, keyPassword). Absent -> release stays unsigned.
val keystoreProps = Properties().apply {
  val f = File(System.getProperty("user.home"), ".android/uavdownloader/keystore.properties")
  if (f.exists()) f.inputStream().use { load(it) }
}

android {
  namespace = "com.teerapolk.uavdownloader"
  compileSdk { version = release(37) { minorApiLevel = 2 } }

  defaultConfig {
    applicationId = "com.teerapolk.uavdownloader"
    minSdk = 29
    targetSdk = 37
    versionCode = 1
    versionName = "1.0.0"
    buildConfigField("String", "SITE", "\"https://uav.teerapol-k.com\"")
  }

  signingConfigs {
    if (keystoreProps.containsKey("storeFile")) create("release") {
      storeFile = file(keystoreProps.getProperty("storeFile"))
      storePassword = keystoreProps.getProperty("storePassword")
      keyAlias = keystoreProps.getProperty("keyAlias")
      keyPassword = keystoreProps.getProperty("keyPassword")
    }
  }

  buildTypes {
    debug {
      // Talks to a dev server on this computer: adb reverse tcp:8766 tcp:8766
      applicationIdSuffix = ".debug"
      buildConfigField("String", "SITE", "\"http://localhost:8766\"")
    }
    release {
      isMinifyEnabled = true
      isShrinkResources = true
      proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
      signingConfig = signingConfigs.findByName("release")
    }
  }
  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }
  buildFeatures {
    buildConfig = true
  }
  dependenciesInfo {
    includeInApk = false
    includeInBundle = false
  }
}

kotlin {
  jvmToolchain(17)
}

dependencies {
  implementation(libs.androidx.core.ktx)
  implementation(libs.androidx.activity)
  testImplementation(libs.junit)
}
