#!/usr/bin/env python3
"""Идемпотентно донастраивает AndroidManifest.xml: разрешения на медиа и http-трафик к вашему серверу."""
from pathlib import Path
import re
import sys

p = Path("android/app/src/main/AndroidManifest.xml")
if not p.exists():
    sys.exit("Нет android/ — сначала выполните: npx cap add android")

xml = p.read_text(encoding="utf-8")
perms = [
    '<uses-permission android:name="android.permission.INTERNET" />',
    '<uses-permission android:name="android.permission.READ_MEDIA_VIDEO" />',
    '<uses-permission android:name="android.permission.READ_MEDIA_AUDIO" />',
    '<uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" android:maxSdkVersion="32" />',
]
for line in perms:
    name = re.search(r'android:name="([^"]+)"', line).group(1)
    if name not in xml:
        xml = xml.replace("</manifest>", f"    {line}\n</manifest>")
if "usesCleartextTraffic" not in xml:
    xml = xml.replace("<application", '<application\n        android:usesCleartextTraffic="true"', 1)
p.write_text(xml, encoding="utf-8")
print("AndroidManifest.xml обновлён")
