# freehand-dsh — пошаговая настройка

Настройка превращает обычный `dsh` в изолированные расширяемые сессии
(FreeHand-окружение, маркетплейс плагинов, роутер сессий). После неё вы
запускаете **сам dsh**, без обёрток.

## 0. Требования

- [dsh](https://github.com/deepseek-ai/deepseek-harness) на PATH (`npm i -g @deepseek-ai/dsh`)
- pnpm на PATH (`npm i -g pnpm`)
- ключ провайдера в окружении, откуда вы запускаете dsh — например `ZAI_TOKEN`
- git (для клонирования репозитория)

## 1. Склонировать репозиторий

```sh
git clone git@github.com:dzharikhin/dsh-freehand.git ~/tools/freehand-dsh
cd ~/tools/freehand-dsh
```

Путь репозитория должен быть постоянным: профили dsh ссылаются на его
каталог `plugins/` через симлинк.

## 2. Настроить dsh (один раз на машину)

### Вариант А — скриптом

```sh
scripts/setup.sh
```

Скрипт выполняет ровно шаги 2a–2c ниже. Полезные переменные окружения:
`DSH_HOME` (если у вас не `~/.dsh`), `FREEHAND_DSH_PNPM` (путь к pnpm),
`FREEHAND_DSH_MARKET_INDEX` (URL индекса маркета).

### Вариант Б — вручную

**2a. Создать два профиля** из shipped-шаблона `acp`:

```sh
dsh --profile freehand-dsh-root --from-default-profile acp --dump-config >/dev/null
dsh --profile freehand-dsh       --from-default-profile acp --dump-config >/dev/null
```

- `freehand-dsh-root` — профиль-**роутер**: процесс, к которому подключается
  редактор и который порождает сессии.
- `freehand-dsh` — профиль-**сеялка**: его патч получает каждая новая сессия
  (это «глобальный дефолт»).

**2b. Слинковать плагины** в оба профиля:

```sh
ln -sfn ~/tools/freehand-dsh/plugins ~/.dsh/profiles/freehand-dsh-root/plugins
ln -sfn ~/tools/freehand-dsh/plugins ~/.dsh/profiles/freehand-dsh/plugins
```

**2c. Положить патчи профилей** (находясь в каталоге репозитория, заменив
плейсхолдеры `{{PNPM_BIN}}` → путь к pnpm из `command -v pnpm` и
`{{MARKET_INDEX_URL}}` → URL индекса маркета, по умолчанию
`http://127.0.0.1:8123/index.json`):

```sh
sed -e "s|{{PNPM_BIN}}|$(command -v pnpm)|g" \
    -e "s|{{MARKET_INDEX_URL}}|http://127.0.0.1:8123/index.json|g" \
    presets/profiles/freehand-dsh-root.patch.yml \
    > ~/.dsh/profiles/freehand-dsh-root/cordis.patch.yml

sed -e "s|{{PNPM_BIN}}|$(command -v pnpm)|g" \
    -e "s|{{MARKET_INDEX_URL}}|http://127.0.0.1:8123/index.json|g" \
    presets/profiles/freehand-dsh.patch.yml \
    > ~/.dsh/profiles/freehand-dsh/cordis.patch.yml
```

Корневой патч выключает стоковый ACP-мост и включает плагин-роутер
`acp-sandbox`; сеялка несёт FreeHand-пресет (один bash, персона, метр,
compact, маркет, без plan-mode/напоминаний/авто-компакшена). Патч сеялки
можно править руками — он применяется ко всем **новым** сессиям
(`scripts/setup.sh` его не перезаписывает при повторном запуске, если
задать `FREEHAND_DSH_KEEP_PATCH=1`).

## 3. Запустить

```sh
dsh --profile freehand-dsh-root
```

Это команда для AgentDock (или любого ACP v1-клиента) в поле «агент».
Ключ провайдера должен быть в окружении этого процесса. Дополнительно
роутер поднимает управляющий сокет
`${XDG_RUNTIME_DIR:-/tmp}/freehand-dsh.sock` для CLI-команд (шаг 6).

## 4. Настроить проект

В корне каждого проекта, где нужны сессии:

### Вариант А — скриптом

```sh
~/tools/freehand-dsh/scripts/project-init.sh /path/to/project
```

### Вариант Б — вручную

```sh
cd /path/to/project
mkdir -p .dsh/skills
cp ~/tools/freehand-dsh/presets/project.patch.yml   .dsh/cordis.patch.yml
cp ~/tools/freehand-dsh/presets/project.package.json .dsh/package.json
printf 'registry=http://127.0.0.1:8123/npm/\n' > .dsh/.npmrc
```

Затем дописать в `AGENTS.md` проекта управляемый блок контракта — содержимое
`presets/AGENTS.md`, обёрнутое маркерами:

```
<!-- freehand-dsh:begin (managed by freehand-dsh init; edit freely) -->
...содержимое presets/AGENTS.md...
<!-- freehand-dsh:end -->
```

(если `AGENTS.md` нет — создать с этим блоком; если есть и блока нет —
дописать в конец). Наконец, в `.gitignore` проекта добавить `.dsh/state/` и
`.dsh/node_modules/`.

Что появляется в проекте:

- `.dsh/cordis.patch.yml` — **проектный слой**: один YAML-список; `[]` —
  плейсхолдер, при добавлении первой строки замените его (не дописывайте
  после него). Действует на все сессии проекта; живые подхватывают правки
  через HMR.
- `.dsh/package.json` — сюда «продвигаются» плагины для всех будущих сессий
  проекта (`cd .dsh && pnpm add <имя>@<версия>` + insert-строка в
  `cordis.patch.yml` с файл-относительным путём
  `./node_modules/<имя>/lib/index.js`).
- `.dsh/state/` — рантайм-состояние сессий (профили, стор, логи);
  в git не попадает.
- `AGENTS.md`-блок — контракт, который видит каждая сессия: слои, как
  расширять, как продвигать плагины.

## 5. Проверить

```sh
cd ~/tools/freehand-dsh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/freehand-dsh doctor
```

`doctor` проверяет: dsh на PATH, оба профиля, симлинки plugins, патчи,
pnpm, ключ в окружении. Все строки должны быть `[OK ]`
(`[warn]` про маркет нормальны, пока маркер не запущен — шаг 6).

Рабочая проверка: запустите `dsh --profile freehand-dsh-root`, подключитесь
редактором и спросите сессию процитировать строку `MARKER: FHDSH-AGENTS-MD`
из инструкций — она должна прийти из `AGENTS.md`.

## 6. Пользоваться

- **Маркет**: сессии сами ходят в индексы из сеялки. Для собственных
  плагинов поднимите локальный маркет и опубликуйте пример:

  ```sh
  .venv/bin/freehand-dsh market serve                # index.json + npm-реестр
  .venv/bin/freehand-dsh market publish examples/dsh-proto-dice
  ```

- **CLI-управление** (через управляющий сокет работающего рута):

  ```sh
  .venv/bin/freehand-dsh status                      # жив ли рут, сколько сессий
  .venv/bin/freehand-dsh new --cwd /path/to/project  # создать сессию, напечатает id
  .venv/bin/freehand-dsh send <id> "задача"          # один ход: ответ + вызовы тулов
  .venv/bin/freehand-dsh sessions                    # все сессии (живые и закрытые)
  .venv/bin/freehand-dsh logs <id>                   # хвост лога сессии (там и [meter]-строки)
  .venv/bin/freehand-dsh close <id>
  ```

- **Продвижение плагина** (делает сама сессия по контракту, либо вы руками):

  ```sh
  cd /path/to/project/.dsh && pnpm add <имя>@<версия>
  ```

  и в `.dsh/cordis.patch.yml` вместо `[]`:

  ```yaml
  - insert:
      - id: tool-<любой-id>
        name: './node_modules/<имя>/lib/index.js'
  ```

  Путь обязан быть файл-относительным: голое имя модуля резолвится только из
  сессионных профилей.

## 7. Обновление тулкита

```sh
cd ~/tools/freehand-dsh && git pull
scripts/setup.sh
```

Симлинк `plugins` подхватывает новые версии плагинов автоматически; патчи
профилей перезаписываются из пресетов (правки сеялки сохраните заранее или
используйте `FREEHAND_DSH_KEEP_PATCH=1`).
