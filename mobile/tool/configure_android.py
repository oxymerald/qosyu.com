"""Adjusts the Android files that `flutter create` generates. Run once from mobile/:

    flutter create --org com.qosyu --project-name qosyu --platforms android .
    python3 tool/configure_android.py

CI does both on the first build and commits the result; after that the files in
mobile/android are ordinary project files. Safe to run again (it skips what is done).
"""
import re
import sys
from pathlib import Path

APPLICATION_ID = "com.qosyu.app"   # same package as the signing key's assetlinks entry
LABEL = "QOSYU"
ANDROID = Path(__file__).resolve().parents[1] / "android"

SIGNING = '''
    signingConfigs {
        // CI writes the keystore from GitHub secrets; for a local build set the same variables.
        val keystore = System.getenv("QOSYU_KEYSTORE_FILE")
        if (!keystore.isNullOrBlank()) {
            create("release") {
                storeFile = file(keystore)
                storeType = "pkcs12"
                storePassword = System.getenv("QOSYU_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("QOSYU_KEY_ALIAS") ?: "qosyu"
                keyPassword = System.getenv("QOSYU_KEYSTORE_PASSWORD")
            }
        }
    }

'''

PERMISSIONS = '''    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
'''

QUERIES = '''        <!-- url_launcher: open 2GIS routes, Telegram and the site. -->
        <intent>
            <action android:name="android.intent.action.VIEW" />
            <data android:scheme="https" />
        </intent>
'''


def fail(message: str) -> None:
    sys.exit(f"configure_android: {message}. The flutter create template changed: update this script.")


def gradle() -> None:
    path = ANDROID / "app" / "build.gradle.kts"
    if not path.is_file():
        fail(f"{path} not found")
    text = path.read_text()
    text, n = re.subn(r'applicationId = "[^"]+"', f'applicationId = "{APPLICATION_ID}"', text, count=1)
    if n != 1:
        fail("applicationId not found")
    if "signingConfigs {" not in text:
        if text.count("    buildTypes {") != 1:
            fail("buildTypes block not found")
        text = text.replace("    buildTypes {", SIGNING.lstrip("\n") + "    buildTypes {", 1)
    old = 'signingConfig = signingConfigs.getByName("debug")'
    new = ('// Release key from CI; without it the APK gets the debug key (installable, not updatable).\n'
           '            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")')
    if old in text:
        text = text.replace(old, new, 1)
    elif 'findByName("release")' not in text:
        fail("release signingConfig line not found")
    path.write_text(text)


def manifest() -> None:
    path = ANDROID / "app" / "src" / "main" / "AndroidManifest.xml"
    text = path.read_text()
    if "android.permission.INTERNET" not in text:
        text = re.sub(r"(<manifest[^>]*>\n)", r"\1" + PERMISSIONS.replace("\\", "\\\\"), text, count=1)
    text = re.sub(r'android:label="[^"]*"', f'android:label="{LABEL}"', text, count=1)
    if 'android:scheme="https"' not in text:
        if "<queries>" not in text:
            fail("<queries> not found in AndroidManifest.xml")
        text = text.replace("<queries>\n", "<queries>\n" + QUERIES, 1)
    if "android.permission.INTERNET" not in text or 'android:scheme="https"' not in text:
        fail("manifest edits did not apply")
    path.write_text(text)


if __name__ == "__main__":
    gradle()
    manifest()
    print("configure_android: done")
