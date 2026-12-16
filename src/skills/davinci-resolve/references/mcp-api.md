# MCP, официальный API и проверка

## Выполнение

`run_script` запускает Python с готовыми `resolve`, `project`; структурный ответ возвращается через `result`. В песочнице нет файловой системы. Прочитай `scripts/resolve_helpers.py` инструментом файловой системы и передай его текст вместе с нужным вызовом в `script` — не переключайся на unsafe только ради импорта:

```python
# <содержимое resolve_helpers.py>
result = inventory(resolve, project)  # без ограничений длительности
# Для явно выбранного пресета: inventory(resolve, project, minimum=6, maximum=20)
# Для всего проекта вместо inventory:
# result = project_inventory(resolve, project, include_paths=True)
```

Если `from fractions import Fraction` вызывает ошибку запрещённого импорта `sys` в `run_script` (наблюдалось в Studio 21.2.1.7), проверь импорт отдельно. Для полного аудита используй разрешённый локальный CLI ниже. Если доступен только MCP, верни исходные `GetDuration()` и `GetSettings()["timelineFrameRate"]` вместе с ID и посчитай `duration_status` вне песочницы. Сохраняй точные дроби до сравнения с границами.

Не печатай все `GetClipProperty()` для сотен клипов: технические метаданные могут занять огромный ответ. Сохраняй полные отчёты в JSON, пользователю возвращай сводку и путь.

Если приложение открыто, но обычный `scriptapp("Resolve")` не выбирает экземпляр, см.
[api-connection-recovery.md](api-connection-recovery.md): runtime, модальные окна, несколько версий и проверенный
вариант явного UUID. Доступ через API не отменяет ограничения AGENTS.md проекта и занятость общего приложения.

Если MCP вернул `Transport closed`, это ошибка соединения, а не доказательство отсутствия API в Resolve. Локальный официальный API — допустимый запасной путь. На Windows в Resolve 21.1+ встроен `ResolvePython/ResolvePython.exe` внутри каталога установки: он уже знает `DaVinciResolveScript`. Уточни реальный каталог установки. Изолированный runtime не добавляет каталог скрипта в `sys.path`; CLI это учитывает.

```powershell
# $resolvePython — найденный ResolvePython.exe; $skill — абсолютный путь навыка.
& $resolvePython "$skill/scripts/resolve_cli.py" audit --output "$out/inventory.json"
& $resolvePython "$skill/scripts/resolve_cli.py" audit --project --include-paths --output "$out/project.json"
& $resolvePython "$skill/scripts/resolve_cli.py" audit --preset "$skill/references/presets/stock.json" --output "$out/stock-audit.json"
& $resolvePython "$skill/scripts/resolve_cli.py" backup --timeline-id '<ID из аудита>' --output "$out/before.drt"
& $resolvePython "$skill/scripts/resolve_cli.py" duplicate --timeline-id '<ID из аудита>' --name '<новое имя>'
```

Обычный `audit` возвращает `items` выбранного таймлайна. В режиме `--project` получишь `pool` из всех бинов и `timelines` с отдельными `items` и FPS. У видео проверяй оба признака `track_enabled` и `clip_enabled`. Включённый клип может быть перекрыт другой дорожкой. Пути добавляются только с `--include-paths`. Папки исходников и экспорта, внутренний монтаж compound и грейды проверяй отдельно по [порядку сверки](export.md#coverage).

Для независимой сверки найди в бинах элементы типа `Timeline` и получи таймлайны через `MediaPoolItem.GetTimeline()`. Сравни ID самих таймлайнов (у записи Media Pool свой ID), затем состав дорожек, включая отключённые элементы. В Studio 21.2.1.7 на SOLAR совпали все 17 таймлайнов и 868 элементов. Для камерных MOV свойство `Usage` совпало с числом вхождений с учётом аудио. Для графики Fusion возможны использования вне дорожек. У PNG-последовательностей раскрой диапазон вида `[0001-0500]` перед проверкой файлов на диске.

CLI не сохраняет проект автоматически. Резервные копии/аудиты пишутся в новые пути. Для внешнего Python смотри штатный `Developer/Scripting/README.md`: нужны 64-битный runtime, модуль и библиотека именно установленного Resolve. Не меняй глобальные переменные среды, если достаточно текущего процесса. Не подключайся обходным способом при явном запрете доступа.

<a id="fusion-files"></a>
## Файлы Fusion

Локальный CLI в режиме `audit --project` автоматически вызывает [fusion_audit.py](../scripts/fusion_audit.py). Обычный вызов `project_inventory` в песочнице MCP по-прежнему читает структуру без доступа к диску. Для поиска битых путей запускай CLI с `--include-paths --output` из примера выше.

- Читай `fusion.summary.affected_references`, затем непустые `issues` в `fusion.references`. Найди план по `timeline_id` и `item_id`, версию по `comp`, источник по `kind`, `node` и `slot`. Пустой список номеров при `unresolved` или `range_mismatch` означает, что проверка пути или диапазона не завершена. При недоступной композиции аудит останавливается.
- Проверяются все обнаруженные MediaIn и Loader, включая запасные версии и отключённые планы. Нода с именем Loader1 может иметь тип MediaIn. Настоящий Loader способен ссылаться на файл вне Media Pool. При сверке его не найдёшь по Usage. Для MediaIn сравнивай `MEDIA_ID` из `MediaProps` с `GetMediaId()` соответствующего медиа.
- Диапазоны в квадратных скобках и нумерованные серии по первому файлу и длине проверяются целиком. Номера в `issues` относятся к файлам серии. Повторные пути проверяются один раз. Для PNG дополнительно сверяются структура и CRC блоков. Декодирование пикселей при необходимости выполняй отдельно.
- Принадлежность ветки итоговому MediaOut, произвольные пути в выражениях и внутренние графы макросов требуют отдельной проверки. Отсутствующий файл в старой версии отметь отдельно от проблемы рабочего монтажа. Аудит не меняет пути.

<a id="resources"></a>
## Плагины, шрифты и LUT

Локальный `audit --project` включает [dependency_audit.py](../scripts/dependency_audit.py). Проверь `resources.summary.issues` и строки `resources.dependencies` со статусом, отличным от `ok`. В `uses` указано число применений, в `locations` — места проблем и примеры для доступных инструментов и шрифтов. Код завершения CLI подтверждает выполнение аудита, проблемы перечислены в самом отчёте.

- У Fusion сверяются ID инструментов с `GetRegAttrs` и доступность файлов модулей, если реестр отдаёт путь. Эффекты на клипах сверяются с `GetEffectsList` по ID. Проверяй также OFX по `GetToolsInNode` в Color, так как `GetEffects` может их пропускать. При наличии только имени требуется однозначное совпадение в нужной категории.
- Для Text+ и Text 3D проверяются семейство и начертание в `Fusion().FontManager.GetFontList()` и читаемость указанного файла. Переменные шрифты в выражениях, отдельные стили символов, субтитры и обычные титры Edit могут требовать просмотра.
- Проверяются Input LUT в Media Pool, LUT в доступных слоях Color клипов, графах таймлайнов и групп, а также FileLUT и OCIOFileTransform в Fusion. LUTBezier — внутренняя кривая. Для относительных путей на Windows проверяется папка `%PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\LUT`. Дополнительные корни фактической библиотеки Resolve указывай повторяемым `--lut-dir "D:\LUTs"`. Не подменяй отсутствующий LUT одноимённым файлом из случайной папки.
- `not_listed` означает отсутствие совпадения в реестре, `ambiguous` — несколько вариантов, `unresolved` — недостаточно данных. Проверь такие случаи в интерфейсе. Доступность файла и регистрация эффекта не подтверждают лицензию, корректность рендера или содержимое LUT. Отдельно проверяй используемые настройки мониторинга, плагины микшера Fairlight и зависимости, скрытые внутри эффектов. Аудит ничего не устанавливает.

## Актуальные сигнатуры

Источник истины: поставляемые с приложением `Developer/Scripting/DaVinciResolveScript.pyi`, `README.md` и `CHANGELOG.md`, либо их актуальная выдача MCP. На Windows обычно находятся под `%PROGRAMDATA%/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting`. Не копируй весь API в навык.

Проверенный базовый набор в **Studio 21.2.0.6, 2026-11-29**:

| Задача | API / проверка |
|---|---|
| Идентификация | `resolve.GetVersionString()`, `project.GetUniqueId()`, `timeline.GetUniqueId()` |
| Аудит | `Timeline.GetSettings()`, `GetTrackCount`, `GetItemListInTrack`; `TimelineItem.GetDuration()` возвращает кадры |
| Сохранение монтажа | `DuplicateTimeline(name)` и `Export(path, resolve.EXPORT_DRT, resolve.EXPORT_NONE)` |
| Подрезка без пересборки | `SetLeftOffset(offset, subframePrecision=False, updateLinkedItems=True)` и `SetRightOffset(...)`, доступны с 21.1.2 |
| Кадр по индексу | `TimelineItem.ExportFrame(frameOffset, options)`, индекс от начала элемента; доступен с 21.1.2, ROI/maxDimension расширены в 21.2 |
| Цвет | `SetCDL({NodeIndex, Slope, Offset, Power, Saturation})`; `GetCDL(nodeIndex)` доступен с 21.2 |
| Свойства | `GetProperties()/SetProperties(dict)`, `GetSpeed()/SetSpeed(dict)`; проверяй ключи в stub |

`Timeline.ExportFrame` использует смещение от начала таймлайна, а не абсолютный record frame. `MediaPoolItem.ExportFrame` — от начала исходника. При `outputType='encodedString'` результат содержит base64: передай в средство показа изображения, не печатай данные в текст. Для файла проверь `success`, существование и размер, затем просмотри изображение.

В живой проверке `SetCDL` с одним `Slope` вернул `False`; полный словарь с `NodeIndex`, `Slope`, `Offset`, `Power`, `Saturation` сработал. Передавай полный набор, даже если поля stub обозначены необязательными. Для изменения одной компоненты сначала прочитай и сохрани остальные.

```python
result = item.ExportFrame(25, {
    "outputType": "file", "filePath": absolute_new_png_path, "maxDimension": 1280
})
```

Не проверяй наличие метода одним `hasattr`: динамические proxy Resolve могут вернуть вызываемый объект для неподдерживаемого имени. Проверяй документацию и фактический результат на тестовых объектах.

<a id="comp-import"></a>
## Импорт Fusion без потери графа

1. Сохрани имена и число композиций и определи активную. Экспортируй её через `ExportFusionComp(path, index)` в новый файл. Для чистого клипа можно создать основу через `AddFusionComp()`. Сохрани блок MediaIn именно этого элемента и существующие ветки при изменении текста.
2. В Studio 21.2.1.7 `ImportFusionComp` заменял активный граф без увеличения числа композиций, в том числе после переименования, сохранения и повторного открытия проекта. Для отдельной версии на тестовой копии с одной композицией вызови `AddFusionComp()`. Сверь имена до и после, проверь появление ровно одной новой пустой версии и активируй её через `LoadFusionCompByName(new_name)`. Только затем импортируй. При неоднозначности остановись до записи. Сверь оба графа по имени, входы MediaOut, ключи и [время Fusion](editing.md#fusion-time).
   - При двух версиях `LoadFusionCompByName` переключал изображение, но мог вернуть объект **другого графа**. После успешного переключения получи объект заново через `GetFusionCompByName(name)`, проверь ожидаемые ноды и только на нём меняй параметры. Сверь вывод через `Timeline.ExportFrame` и проверь сохранность первой версии отдельно.
3. Старое имя не доказывает, что композиция пустая. Сверь повторный экспорт графа с ожидаемым и проверь изменённые кадры. Если `ExportFrame` и ключи расходятся, уточни версию и время, затем проверь свежий контрольный MOV.

## Ограничения и восстановление

- В проверенном Graph API нет документированных методов добавления обычной Color-ноды и настройки нативных порогов Motion Effects NR. `AddEffect` для OFX/Fusion не означает доступ к этим контролам. Если нового API нет, подготовь нативную ноду/пресет через UI и проверь результат. Не подменяй NR размытием.
- `ApplyGradeFromDRX` может заменить существующий грейд. Не используй его как неявный append. Сверяй сигнатуру текущего stub, слои и режим применения; сохраняй исходный грейд.
- MCP-таймаут не отменяет уже выполненные записи. Длинные операции дели на небольшие партии с readback; при сбое остановись и сохрани прогресс. `GrabAllStills` может продолжиться после таймаута — сначала проверь альбом.
- В старом потоке seek → `GrabStill` захват мог опережать декодирование и давать прошлый кадр. Предпочитай индексный `ExportFrame`, проверяй содержимое; произвольная задержка не доказывает готовность viewer.

## Практические наблюдения (Studio 21.2.0.6, 2026-11-29)

- Названия инструментов зависят от сессии. Здесь два MCP-сервера, `DaVinci_Resolve` и `DaVinci_Resolve_Studio`, оба подключены к одному запущенному Resolve. Бери один и не смешивай вызовы. Их `get_resolve_status` может сообщать более старую версию, чем `resolve.GetVersionString()`: ориентируйся на вторую.
- Песочница `run_script` блокирует часть импортов (например, `traceback`) и не даёт `time`/`sleep`. Ошибки лови через `try/except` и возвращай `repr(e)` в `result`.
- Fusion доступен из `run_script`: `item.AddFusionComp()`, `item.GetFusionCompByIndex(1)`, `comp.AddTool(id, -32768, -32768)`, `comp.FindTool('MediaIn1')`, `tool.ConnectInput('Input', other)`, `tool.SetInput(name, value)`, `tool.GetInputList()`. `GetFusionCompNameList()` и `GetAttrs()['COMPS_Name']` могут показывать разные имена композиции, обращайся по индексу.
- **Модальные окна Resolve вешают MCP.** Пока на экране открыто окно («Open File» для Loader, «reset your trimming and extend settings?», «Are you sure you wish to do this?» при отмене рендера композиции), вызовы MCP не возвращаются 30 минут (`sent no response or progress for 1800s`), параметр `timeout` не помогает, `GetCurrentPage()` возвращает `None`. Перед и после операций с Loader и с трекерами делай `screenshot` через Computer Use и закрывай окно. Запросы после зависшего вызова могут ждать в очереди, пока он не завершится.
- Не используй `hasattr` для объектов Fusion (`PyRemoteObject`): прокси возвращает `True` для любого имени. Смотри `dir()` и пробуй вызов.
- `AddEffect('ofx', id)` создаёт эффект, `GetEffects()` OFX-эффекты не возвращает. Список доступных id: `resolve.GetEffectsList('video')`.
- Параметры рендера: `Resolve.ExportRenderPreset(name, path)` создаёт папку `path` с XML внутри. `LoadRenderPreset` перезаписывает текущие настройки. Подробности и порядок экспорта: [export.md](export.md).
- Свойства Media Pool-клипа (`Input Color Space` и другие) общие для всех таймлайнов. Меняй их только на тестовом клипе.
- Объект `Effect` (OFX) не даёт доступа к параметрам. Для Fusion-инструментов параметры доступны через `GetInputList` и `SetInput`, но кнопки (анализ, рендер) из скрипта не срабатывают: см. [removal.md](removal.md).

## Воспроизводимые проверки

```powershell
python -B -m unittest discover -s "$skill/tests" -v
# Найди ffmpeg отдельно. Создай новый тестовый файл, не пользовательский исходник.
& $ffmpeg -hide_banner -loglevel error -f lavfi -i 'testsrc2=size=640x360:rate=25:duration=12' -an -c:v libx264 -pix_fmt yuv420p -threads 2 -n "$out/fixture.mp4"
& $resolvePython "$skill/scripts/live_smoke.py" --media "$out/fixture.mp4" --output-dir "$out/live"
```

Живая проверка 21.2.0.6 прошла: 250 кадров при append диапазона `[0, 250)`, дублирование с восстановлением выбора, подрезка до 175 кадров с точным readback и сохранением исходного тестового клипа, CDL, индексный PNG, ненулевой DRT, удаление тестовых таймлайнов/бина и восстановление исходных таймлайна/страницы/папки. Аудит реального таймлайна также выполнен без записи. MCP в этой проверке был недоступен; вызовы выполнены официальным локальным API. Это не проверка всех вариантов ретайминга, всех FPS или визуального качества WB/NR.
