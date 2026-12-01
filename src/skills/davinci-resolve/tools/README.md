# Инструменты безопасной работы с Resolve

Проверено в Studio 21.2.0.6 на Windows 11, в проекте-песочнице `CLAUDE_SANDBOX`.

| Файл | Зачем |
|---|---|
| `dialog_watchdog.ps1` + `dialog_rules.json` | Сторож модальных окон Resolve. Сам нажимает нужную кнопку по правилам, чтобы вызов API не завис. |
| `ext_run.py` | Запускает скрипт Resolve отдельным процессом с жёстким лимитом времени и (по желанию) со сторожем. Зависший процесс убивается. |
| `resolve_session.py` | `snapshot` / `restore` / `cleanup_tests` / `render_clip` / `export_frames`: вернуть всё как было, удалить тестовое, отрендерить и проверить файл. |
| `img_tools.py` | Проверки по кадрам: сетка для измерения углов, контур на кадре, монтаж, сравнение, ffprobe. |
| `uia_dump.ps1` | Дамп окон Resolve через UI Automation (для новых правил сторожа). Использовать осторожно: он обходит дерево окна, не запускай его во время создания окон. |
| `setup_env.ps1` | Воссоздаёт изолированный Python (OpenCV, numpy, Pillow, pycairo, scipy) в `C:\Users\biggora\.claude\tools\resolve-env`. |
| `selftest_dialog.py` | Проверка, что сторож работает (создаёт окно «reset trimming» в проекте-песочнице). |

## Порядок безопасной работы

1. **Тесты только в проекте `CLAUDE_SANDBOX`** (в нём лежат `SB_TIMELINE` и копия клипа). Пользовательские проекты не трогать без нужды. Менять проект API (`LoadProject`) только после `SaveProject`, и вернуть обратно в конце.
2. **Лимит MCP.** В `~/.claude/settings.json` задано `env.CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT = 120000` (2 минуты). Действует в новых сессиях. Без него зависший вызов ждёт 30 минут.
3. **Рискованные операции** (Loader, `AddTool`, Fusion-трекеры, отмена рендера композиции, `ImportFusionComp`) запускай так:
   - внешним скриптом через `ext_run.py --watchdog --timeout N` (процесс убивается по таймауту, окна закрываются сами);
   - либо, если нужен именно MCP, сначала запусти сторож в фоне: `powershell -NoProfile -File tools/dialog_watchdog.ps1 -MaxSeconds 120 -LogFile <лог>` (Bash `run_in_background` или с `&`).
4. **Если вызов уже завис**: открой второй процесс `powershell -NoProfile -File tools/dialog_watchdog.ps1 -Once` (закроет открытые окна) или сделай `screenshot` Computer Use.
5. **Состояние пользователя**: в начале `snapshot`, в конце `restore` и `cleanup_tests`, в отчёте страница и таймлайн.

## Запуск внешнего скрипта

```
"C:\Program Files\Blackmagic Design\DaVinci Resolve\ResolvePython\ResolvePython.exe" tools\ext_run.py ^
    --script my.py --timeout 60 --watchdog
```

Если первая строка `my.py` равна `# ext_run: header`, в скрипте уже есть `resolve`, `project`, `json`, `sys`, `time`. Ответ: JSON с `ok`, `timed_out`, `stdout`, `stderr`, `watchdog_events`. Внешний скрипт может использовать `time.sleep` (в песочнице `run_script` его нет), поэтому ожидание рендера делай там.

## Правила сторожа (`dialog_rules.json`)

| id | Окно | Действие | Проверено |
|---|---|---|---|
| `loader_reset_trimming` | «Do you want to reset your trimming and extend settings?» (класс `Fusion::AppMsgDialog`) | Yes | да, и из MCP, и из внешнего скрипта |
| `loader_open_file` | «Open File» (класс `#32770`) | подставить путь из `-OpenFilePath` и Open, без пути Cancel | Cancel: да; с путём: нет |
| `cancel_current_render` | «Are you sure you wish to do this? … cancel the current render!» | Yes | нет (правило по скриншоту) |

Новое окно: открой его, сними `uia_dump.ps1 -Depth 4`, добавь правило (класс окна, регулярное выражение по тексту, имя кнопки). Неизвестные окна сторож **не трогает**, а пишет в лог событие `unknown` с текстом.

**Статус сторожа.** Первая версия (опрос дерева UI Automation главного окна) прошла проверки на «reset trimming» из MCP и из внешнего скрипта, но при самопроверке Resolve перестал отвечать, а окно, которое надо было подтвердить, я не нашёл (см. «Resolve завис: сначала найди окно» в `references/troubleshooting.md`: окно было закрыто окнами пользователя). Текущая версия находит окна через Win32 и обращается к UI Automation только к одному окну диалога. Проверено 2026-11-30 на живом Resolve в песочнице: `selftest_dialog.py --watchdog` закрыл «reset trimming» (событие `handled`, `invoke`), скрипт завершился за секунды, Resolve отвечал, лишних окон не осталось. Не проверены: `loader_open_file` с путём и `cancel_current_render`; `AddTool('Loader')` на странице Edit окно «Open File» не открыл (оно появляется на странице Fusion). Если Resolve «завис», сначала выведи его на передний план и посмотри экран.

Как устроено: диалоги Resolve (Qt) видны через UI Automation как окна внутри главного окна. Qt-кнопки нажимаются `InvokePattern`, классические Win32-кнопки («Open», «Cancel» в Open File) через `BM_CLICK` на дескриптор. Подробности и грабли в `references/troubleshooting.md`.
