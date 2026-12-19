# Аниме-эдит · авто-монтаж под TikTok

Мобильное приложение (APK) + сервер на FastAPI/FFmpeg. Выбираете 2–12 клипов и трек, приложение само находит
бит и дроп, режет под музыку и выдаёт 1/3/5 вариантов готового MP4 с описанием и хэштегами.
Всё на бесплатных инструментах: FFmpeg, librosa, (опционально) faster-whisper.

```
anime-edit-mvp/
├── .github/workflows/build-apk.yml   # сборка app-debug.apk на каждый push
├── android/                          # Capacitor-обёртка (Android)
├── frontend/                         # интерфейс: index.html, app.js, style.css, tailwind.css
├── backend/
│   ├── main.py                       # API: загрузка, прогресс, скачивание, очистка
│   ├── audio_analyzer.py             # librosa: BPM, биты, дроп
│   ├── editor.py                     # весь монтаж на чистом FFmpeg
│   ├── styles/mono_drop.json         # «Атмосферный ч/б дроп»
│   ├── styles/voice_drop_shake.json  # «Интро + дроп»
│   ├── smoke_test.py                 # проверка пайплайна на синтетических файлах
│   ├── Dockerfile, requirements.txt, requirements-whisper.txt
├── scripts/patch_android.py          # разрешения и сеть в AndroidManifest
├── capacitor.config.json, package.json, tailwind.config.js
```

## Шаг 1. Загрузите проект на GitHub

1. Создайте на github.com новый репозиторий (например `anime-edit-mvp`).
2. Загрузите в него всё содержимое этой папки (через `git push` или «Add file → Upload files»).
3. Открыв вкладку **Actions**, вы увидите запуск «Build Android APK» — он стартует сам при каждом `push`.

## Шаг 2. Поднимите сервер (Render или Railway)

**Render:** New → Web Service → подключите репозиторий → *Root Directory* `backend` → *Runtime* Docker → Create.
**Railway:** New Project → Deploy from GitHub → в настройках сервиса *Root Directory* `backend` (Dockerfile подхватится сам) →
*Settings → Networking → Generate Domain*.

Проверка: откройте `https://ваш-адрес/api/health` — должно вернуться `{"ok":true,"ffmpeg":true,...}`.

Полезные переменные окружения (необязательно):

| Переменная | Что делает | По умолчанию |
|---|---|---|
| `MAX_UPLOAD_MB` | лимит суммарной загрузки | 700 |
| `JOB_TTL_MINUTES` | через сколько минут удалять готовые файлы | 180 |
| `X264_PRESET` | скорость кодирования (`ultrafast`…`medium`) | veryfast |
| `FFMPEG_THREADS` | потоки FFmpeg | 2 |
| `MAX_PARALLEL_JOBS` | сколько задач считать одновременно | 1 |

**Авто-субтитры (по желанию):** добавьте в Docker build-аргумент `WITH_WHISPER=1` (Render: *Environment → Docker Build Arguments*;
Railway: переменная `WITH_WHISPER=1`). Модель выбирается `WHISPER_MODEL` (`tiny` по умолчанию). Без этого
переключатель субтитров просто покажет предупреждение, а монтаж пройдёт.

> Бесплатные тарифы засыпают и дают мало памяти: первый запрос после простоя может идти до минуты, а длинные
> 5 вариантов в 1080p собираются заметно дольше. Для начала берите 1 вариант и клипы покороче.

## Шаг 3. Скачайте APK на телефон

1. GitHub → **Actions** → последний зелёный запуск «Build Android APK» → внизу **Artifacts → app-debug-apk**.
2. Скачайте zip (прямо с телефона или с компьютера), распакуйте — внутри `app-debug.apk`.
3. Откройте APK на телефоне и разрешите установку из неизвестных источников.
4. В приложении нажмите на индикатор **«сервер»** справа вверху, вставьте адрес вашего Render/Railway и нажмите «Проверить связь».
   Адрес хранится на телефоне — пересобирать APK при смене сервера не нужно.

## Как это работает

1. **Звук и анализ.** Из MP3/MP4 берётся звук, librosa определяет BPM, биты и дроп — самое резкое нарастание
   громкости, атак и баса после тихого/голосового интро.
2. **Окно трека.** Берётся кусок: интро перед дропом + 18–20 секунд после него. Монтаж режется по битам.
3. **Сборка.** Каждый план нарезается FFmpeg (кроп 1:1 или 9:16, 30 fps), склеивается, затем один финальный проход
   даёт цветокоррекцию, виньетку, зерно, вспышку, текст, субтитры, водяной знак, уход в чёрный и нормализацию громкости.
4. **Чистка.** Загруженные файлы и промежуточные куски удаляются сразу после рендера; готовые MP4 хранятся до кнопки
   «Очистить» или до истечения `JOB_TTL_MINUTES`.

## Свои стили

Пресеты — обычные JSON в `backend/styles/`: длительность интро, ритм нарезки (`cut_pattern` — сколько битов на склейку),
тип акцента (`glitch_zoom` / `shake_zoom`), готовые строки цветокоррекции FFmpeg, подписи и хэштеги.
Новый файл появится в API автоматически (`/api/styles`); чтобы вывести его кнопкой, добавьте пресет в `frontend/app.js` (`PRESETS`) и `index.html`.

## Локальная проверка

```bash
cd backend && pip install -r requirements.txt && python smoke_test.py   # нужен ffmpeg
uvicorn main:app --reload                                              # сервер на :8000
cd .. && npm install && npm run build:css && npm run serve             # интерфейс на :5173
```
Если правите классы Tailwind в `frontend/`, пересоберите стили: `npm run build:css` (в CI это происходит само).
