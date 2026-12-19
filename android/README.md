# android/

Это нативная обёртка **Capacitor 6** (Android). Папка создана командой `npx cap add android`,
а `frontend/` копируется внутрь при каждой сборке командой `npx cap sync android`.

- `scripts/patch_android.py` добавляет в `AndroidManifest.xml` разрешения на чтение видео/аудио
  из галереи, `INTERNET` и `usesCleartextTraffic` (чтобы работал и `http://`, и `https://` сервер).
- Выбор видео и трека — через системный выбор файлов (`<input type="file">`), он открывает галерею.
- Скачивание MP4 открывается через `@capacitor/browser`: загрузка идёт в папку «Загрузки».
- Локальная сборка: `npm install && npm run sync && cd android && ./gradlew assembleDebug`
  (нужны JDK 17 и Android SDK). APK: `android/app/build/outputs/apk/debug/app-debug.apk`.
