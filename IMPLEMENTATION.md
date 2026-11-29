# Состав загрузки

Раздел `[content]` в `config.toml` решает, какие файлы скачивать и что встроить в видео. Разбор находится в `load_content_settings` в `ytdl/theme.py`. Команды yt-dlp собирает `build_argvs` в `ytdl/runner.py`. Готовность файла во время загрузки проверяет `artifacts_ready` в `ytdl/state.py`. При открытии каталога `reconcile` её не вызывает.

```toml
[content.video]
file = true
audio = true
cover = true
format = "mp4"       # origin | mp4 | webm
quality = "best"     # best | 2160 | 1440 | 1080 | 720 | 480

[content.audio]
file = false
format = "origin"    # origin | m4a | mp3 | opus
quality = "best"

[content.subtitle]
file = true
format = "origin"    # origin | vtt | srt
langs = "ru"

[content.cover]
file = false
format = "origin"    # origin | jpg | png | webp
quality = "best"

[content.info]
file = true
```

Отсутствие секции или неверное значение ключа оставляет значение по умолчанию для этого поля. Число `1080` и строка `"1080"` для качества видео равнозначны. Неверный список языков оставляет `ru`. Те же ключи в файле списка накладываются после `config.toml`; как именно — в разделе «Настройки в файле списка».

`video.file` пишет видеофайл. `quality` ограничивает только высоту картинки. `audio = true` добавляет в этот файл лучший звук, без ограничения по высоте: `bv*+ba/b` или `bv*[height<=N]+ba/b[height<=N]`. `audio = false` даёт картинку без звука: `bv*` или `bv*[height<=N]`. `format` задаёт контейнер через `--merge-output-format`; `origin` контейнер не переопределяет. `cover = true` встраивает лучшую обложку (`--embed-thumbnail`). Пока `video.file = false`, `audio` и `cover` этой секции не действуют.

`[content.audio]` — отдельный файл лучшего звука. `format` выбирает контейнер: `origin` передаёт yt-dlp `--audio-format best`, остальные значения передаются как есть. `quality` пока принимает только `best`. Если видеофайл уже содержит звук, звук извлекается в том же вызове с `--keep-video`. Если видео без звука или видеофайла нет, аудиофайл запрашивается вторым вызовом yt-dlp.

`[content.subtitle]` пишет субтитры выбранных языков, авторские и автоматические. `srt` и `vtt` конвертируются, `origin` оставляет формат YouTube. Пустой или неразобранный `langs` при включённом `file` не добавляет аргументы субтитров. Отсутствие субтитров у ролика не мешает успеху, если запрошен видеофайл или аудиофайл. Когда запрошены только субтитры, успех требует непустой файл одного из языков.

`[content.cover]` пишет обложку отдельным файлом (`--write-thumbnail`). `jpg`, `png` и `webp` конвертируются. Это не встроенная обложка видео.

`[content.info]` пишет `<id>.info.json`.

Во время загрузки ролик становится `done`, когда на диске есть каждый запрошенный файл: видео (`mp4`, `webm` или для `origin` один из `mp4`/`webm`/`mkv`), аудио (`m4a`/`mp3`/`opus` или любой звуковой контейнер для `origin`), картинка обложки и `info.json`. Встроенная обложка отдельно не проверяется. Если ни один файл не выбран, очередь не стартует и программа сообщает `Nothing selected in [content]`.

Если нужного файла нет, его `id` снимается из `.ytdl/archive.txt` перед вызовом yt-dlp. При следующем открытии каталога этот файл снова решает, что уже скачано: каждый `id` из `.ytdl/archive.txt` получает статус `done`, кроме `excluded`. Статус `done`, уже записанный в `.ytdl/state.json`, сохраняется и без строки архива. Ролики в корне папки загрузки при этом не просматриваются. Прерванный `downloading` без живого процесса и без строки в архиве возвращается в начало очереди.

# Настройки в файле списка

Объект каталога может задать папку загрузки и состав файлов для этого списка. Голый массив роликов таких ключей не имеет: папка и состав берутся как раньше. Разбор ключей делает `load_source` в `ytdl/sources.py`. Папку применяет `prepare` в `ytdl/library.py`. Состав собирает `load_content_settings` в `ytdl/theme.py` и кладёт в `Prepared.content`. Экран (`start_download` и `_download` в `ytdl/session.py`) и команда `start` в `ytdl/cli.py` читают этот профиль и передают его в `run_queue`.

```json
{
  "paths": { "output": "downloads" },
  "content": {
    "video": { "file": true, "audio": true, "cover": true, "format": "mp4", "quality": "best" },
    "audio": { "file": false, "format": "origin", "quality": "best" },
    "subtitle": { "file": true, "format": "origin", "langs": "ru" },
    "cover": { "file": false, "format": "origin", "quality": "best" },
    "info": { "file": true }
  },
  "videos": []
}
```

`paths.output` — строка с путём. Пробелы по краям снимаются. Пустая строка, нестрока и отсутствие ключа оставляют путь незаданным. Каталог сам папку не создаёт.

Корень загрузки выбирается так. Флаг `--out` задаёт корень, и `paths.output` списка не читается: `_main` вызывает `prepare` с `honor_catalog_output=False`. Без флага `resolve_locations` по-прежнему берёт существующую папку из `[paths].output` в `config.toml`, иначе `downloads/`. Затем `prepare` с `honor_catalog_output=True` заменяет этот корень, если `paths.output` списка указывает на уже существующую директорию. Относительный путь считается от текущей папки. Ролики по-прежнему пишутся в `корень / имя файла`.

`content` — объект с секциями `video`, `audio`, `subtitle`, `cover` и `info` и теми же ключами, что в `config.toml`. Отсутствие `content` или значение не-объект оставляют наложение пустым. Сначала применяются значения по умолчанию, затем `config.toml`, затем ключи списка. Указанный и разобранный ключ заменяет уже принятое значение. Пропущенный ключ и неверное значение (`format`, `quality`, `langs`) его не затирают. Лишние ключи игнорируются. Ошибкой загрузки это не является. Ошибками остаются только `sort`, `from`, `to` и поля ролика.

Корневой `sort` по-прежнему перекрывает `[catalog].sort` и принимает только `asc` и `desc`. Вложенный `catalog` в файле списка не читается. `[download]`, `[screen]` и `[colors]` остаются только в `config.toml`.

Профиль фиксируется при открытии списка. Повторное чтение одного `config.toml` в момент `start` его не подменяет. Вызов `run_queue` без переданного профиля по-прежнему читает только `config.toml`.

```mermaid
flowchart TD
  open[Открытие списка]
  open --> outFlag{"Есть --out?"}
  outFlag -->|да| cliOut[Корень из флага]
  outFlag -->|нет| catalogOut{"paths.output — существующая папка?"}
  catalogOut -->|да| fileOut[Корень из списка]
  catalogOut -->|нет| configOut["config.toml или downloads/"]
  cliOut --> folder["корень / имя файла"]
  fileOut --> folder
  configOut --> folder
  open --> profile["дефолт, затем config.toml, затем content списка"]
```

# Отметка строк

На вкладках Search, Queue, Failed и Excluded `Shift+Up`, `Shift+Down` и `Insert` инвертируют отметку строки под курсором. Это делает `shift_move` у `_Screen` в `ytdl/session.py`: если `id` уже есть в `marks`, он удаляется, иначе добавляется, после чего курсор сдвигается на одну видимую строку. `Shift+Up` шагает вверх, `Shift+Down` и `Insert` шагают вниз. Каждый шаг независим. Шаг назад переключает ту строку, на которой курсор стоит сейчас.

На краю списка курсор остаётся, и повтор той же клавиши переключает ту же строку ещё раз. Пустой список только обнуляет индекс. Строка со статусом `done` не меняется. На вкладке Done те же клавиши только двигают курсор. Up, Down, Page Up и Page Down отметки не трогают.

`Ctrl+A` (`toggle_all`) по-прежнему отмечает или снимает все видимые строки. Отметки — множество `id` в памяти (`marks`). В `state.json` они не пишутся и сохраняются при смене вкладки. `Enter`, `Delete` и `Ctrl+E` по-прежнему действуют на отмеченные видимые строки, а если таких нет — на строку под курсором. В подсказке написано `Shift+Up/Down: Mark` и `Insert: Mark`. Клавиши `Ctrl+Space` нет.

```mermaid
flowchart TD
  key[Shift+стрелки или Insert]
  key --> doneTab{Вкладка Done?}
  doneTab -->|да| moveOnly[Сдвинуть курсор]
  doneTab -->|нет| row{Строка done?}
  row -->|да| step[Сдвинуть курсор на шаг]
  row -->|нет| flip[Переключить звезду]
  flip --> step
```

# Рамка на экране выбора каталога

Когда каталогов несколько, `choose_source` в `ytdl/session.py` открывает экран выбора. Над меткой `SELECT A SOURCE` функция `source_banner` рисует три строки: скруглённую рамку и внутри строку `YTDL | <версия>`. Слева и справа от этой строки ровно один пробел, поэтому более длинный номер расширяет рамку, а не оставляет пустое место с одной стороны. Обводка (`app_border`) берёт цвет `source_header`, тот же, что заливка метки `SELECT A SOURCE` (по умолчанию `ansiyellow`). Название белое (`app_name`), разделитель и номер серые (`app_version`, `#888888`). Цвета названия и номера заданы в `_style` и не читаются из `config.toml`.

Номер берётся из `ytdl.__version__` в `ytdl/__init__.py`. То же значение `pyproject.toml` отдаёт в пакет через `[tool.setuptools.dynamic]`. В `README.md` оно записано строкой `Version <номер>`, в `README.ru.md` — `Версия <номер>`.

Окно выбора создаётся с `always_hide_cursor=True`, поэтому текстовый курсор не рисуется перед рамкой. Текущая строка по-прежнему отмечается префиксом `>`. Один файл каталога `choose_source` открывает сразу и экран с рамкой не показывает. Список файлов, метка `SELECT A SOURCE` и подсказки на экране выбора не меняются.

```mermaid
flowchart TD
  launch[Запуск без команды]
  launch --> count{Сколько JSON?}
  count -->|один| open[Открыть каталог]
  count -->|несколько| banner[Рамка YTDL и номер]
  banner --> pick[Выбор файла]
```

# Служебные файлы в .ytdl

Очередь, журнал, архив yt-dlp и файлы управления лежат в `downloads/<каталог>/.ytdl/`. Ролики, `<id>.info.json`, субтитры, обложка, отдельный звук и недокачанный `.part` остаются в корне каталога. Путь собирает `meta_dir` в `ytdl/library.py`. Файлы с теми же именами в корне каталога не читаются и не переносятся.

`prepare` читает и пишет `.ytdl/state.json`, затем `reconcile` в `ytdl/state.py` читает `.ytdl/archive.txt` через `archive_ids`. `run_queue` в `ytdl/runner.py` дописывает `.ytdl/download.log` и передаёт yt-dlp `--download-archive` на `.ytdl/archive.txt`. `release_archive` правит этот же файл. `acquire_lock` и `release_lock` создают `pid` и `.lock` в `.ytdl`. `running_pid` смотрит только туда. `stop_path` — это `.ytdl/stop`; `request_stop` пишет его и никуда больше.
