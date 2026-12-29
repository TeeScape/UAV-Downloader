# Android app

`android/` is a small Kotlin app that shows `https://uav.teerapol-k.com` and adds what a browser tab cannot do: links shared from other apps, system downloads into `Download/UAV`, fullscreen video that turns the screen, and a useful Back button. Web changes appear in the app by themselves; only changes under `android/` need a new APK.

## Build

```bash
cd android && ./gradlew testDebugUnitTest lintDebug assembleRelease
```

The APK is `android/app/build/outputs/apk/release/app-release.apk`. Raise `versionCode` and `versionName` in `android/app/build.gradle.kts` for each release.

Signing reads `~/.android/uavdownloader/keystore.properties` (outside the repo; without it the APK is unsigned). Keep a backup of that folder: an update signed with another key cannot be installed over the old app.

## Try it against a local server

The debug build is a separate app ("UAV Debug") that opens `http://localhost:8766`. Start the web server on port 8766, then:

```bash
adb reverse tcp:8766 tcp:8766
```
