# dsh-freehand — пошаговая настройка

Настройка превращает обычный `dsh` в изолированные расширяемые сессии
(FreeHand-окружение, маркетплейс плагинов, роутер сессий). После неё вы
запускаете **сам dsh**, без обёрток.

## 0. Требования

- [dsh](https://github.com/deepseek-ai/deepseek-harness) на PATH (`npm i -g @deepseek-ai/dsh`)
- pnpm на PATH (`npm i -g pnpm`) — нужен для установки плагинов
- ключ провайдера в окружении, откуда вы запускаете dsh (например `ZAI_TOKEN`)
- git (для клонирования репозитория)
- настроенные провайдеры в `~/.dsh/cordis.patch.yml` — **как у вас уже
  настроено** (см. шаг 3; тулкит не управляет списком провайдеров)

## 1. Склонировать репозиторий

```sh
git clone git@github.com:dzharikhin/dsh-freehand.git ~/tools/dsh-freehand
cd ~/tools/dsh-freehand
```

Путь репозитория должен быть постоянным: профили dsh ссылаются на его
каталог `plugins/` через симлинк.

## 2. Настроить dsh (один раз на машину)

### Вариант А — скриптом

```sh
scripts/setup.sh
```

Скрипт выполняет ровно шаги 2a–2c ниже. Переменные окружения: `DSH_HOME`
(если у вас не `~/.dsh`), `FREEHAND_DSH_LOCAL_MARKET_INDEX` (добавить
локальный маркет вторым индексом), `FREEHAND_DSH_KEEP_PATCH=1` (не
перезаписывать вашу правку сеялки).

### Вариант Б — вручную

**2a. Создать два профиля** из shipped-шаблона `acp`:

```sh
dsh --profile dsh-freehand-root --from-default-profile acp --dump-config >/dev/null
dsh --profile dsh-freehand      --from-default-profile acp --dump-config >/dev/null
```

- `dsh-freehand-root` — профиль-**роутер**: процесс, к которому подключается
  редактор и который порождает сессии.
- `dsh-freehand` — профиль-**сеялка**: его патч получает каждая новая сессия
  (это «глобальный дефолт»).

**2b. Слинковать плагины** в оба профиля:

```sh
ln -sfn ~/tools/dsh-freehand/plugins ~/.dsh/profiles/dsh-freehand-root/plugins
ln -sfn ~/tools/dsh-freehand/plugins ~/.dsh/profiles/dsh-freehand/plugins
```

**2c. Положить патчи профилей** (находясь в каталоге репозитория):

```sh
cp presets/profiles/dsh-freehand-root.patch.yml ~/.dsh/profiles/dsh-freehand-root/cordis.patch.yml
cp presets/profiles/dsh-freehand.patch.yml      ~/.dsh/profiles/dsh-freehand/cordis.patch.yml
```

Корневой патч выключает стоковый ACP-мост и включает плагин-роутер
`acp-sandbox`; сеялка несёт FreeHand-пресет (один bash, персона, метр,
compact, публичный маркетплейс, без plan-mode/напоминаний/авто-компакшена).
Патч сеялки можно править руками — он применяется ко всем **новым** сессиям
(при повторном запуске сетапа сохраните его: `FREEHAND_DSH_KEEP_PATCH=1`).

## 3. Провайдеры и модель — в вашем `~/.dsh`

Тулкит не управляет списком провайдеров. Роутер передаёт каждой сессии ваш
домашний слой `~/.dsh/cordis.patch.yml` **после** сеялки — то, что у вас
настроено, побеждает пресет. Если файла нет — создайте; минимальный пример
для zai (ключ `ZAI_TOKEN` берётся из окружения процесса dsh):

```yaml
- insert:
    - id: llm-pi-ai-zai
      name: '@deepseek-ai/dsh-llm-pi-ai/provider'
      config:
        provider: zai
        apiKeyEnv: ZAI_TOKEN
- id: acp
  config:
    provider: zai
    model: glm-5.3
- id: agent-default-model
  config:
    provider: zai
    model: glm-5.3
```

## 4. Запустить

```sh
dsh --profile dsh-freehand-root
```

Это команда для AgentDock (или любого ACP v1-клиента) в поле «агент».
Дополнительно роутер поднимает управляющий сокет
`${XDG_RUNTIME_DIR:-/tmp}/dsh-freehand.sock` для CLI-команд (шаг 7).

## 5. Настроить проект

В корне каждого проекта, где нужны сессии:

### Вариант А — скриптом

```sh
~/tools/dsh-freehand/scripts/project-init.sh /path/to/project
```

### Вариант Б — вручную

```sh
cd /path/to/project
mkdir -p .dsh/skills
cp ~/tools/dsh-freehand/presets/project.patch.yml   .dsh/cordis.patch.yml
cp ~/tools/dsh-freehand/presets/project.package.json .dsh/package.json
```

Затем дописать в `AGENTS.md` проекта управляемый блок контракта — содержимое
`presets/AGENTS.md`, обёрнутое маркерами:

```
<!-- dsh-freehand:begin (managed by dsh-freehand init; edit freely) -->
...содержимое presets/AGENTS.md...
<!-- dsh-freehand:end -->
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

## 6. Проверить

```sh
cd ~/tools/dsh-freehand
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/dsh-freehand doctor
```

`doctor` проверяет: dsh и pnpm на PATH, оба профиля, симлинки plugins,
патчи, публичный маркетплейс, ключ в окружении. Все строки должны быть
`[OK ]` (`[warn]` — некритичны).

Рабочая проверка: запустите `dsh --profile dsh-freehand-root`, подключитесь
редактором и спросите сессию процитировать строку
`MARKER: DSH-FREEHAND-MARKER` из инструкций — она должна прийти из
`AGENTS.md`.

## 7. Пользоваться

- **Маркетплейс**: по умолчанию сеялка настроена на публичный индекс
  сообщества (`awesome-dsh-plugin` → format-1, обновляется ежедневно) —
  сессии ставят плагины через `plugin_market`/`plugin_manager` без всякого
  сервера. Собственный локальный маркет (для своих плагинов):

  ```sh
  .venv/bin/dsh-freehand market serve                # index.json + npm-реестр
  .venv/bin/dsh-freehand market publish examples/dsh-proto-dice
  ```

  и добавьте его URL вторым индексом в патч сеялки (или через
  `FREEHAND_DSH_LOCAL_MARKET_INDEX` в `scripts/setup.sh`).

- **CLI-управление** (через управляющий сокет работающего рута):

  ```sh
  .venv/bin/dsh-freehand status                      # жив ли рут, сколько сессий
  .venv/bin/dsh-freehand new --cwd /path/to/project  # создать сессию, напечатает id
  .venv/bin/dsh-freehand send <id> "задача"          # один ход: ответ + вызовы тулов
  .venv/bin/dsh-freehand sessions                    # все сессии (живые и закрытые)
  .venv/bin/dsh-freehand logs <id>                   # хвост лога сессии (там и [meter]-строки)
  .venv/bin/dsh-freehand close <id>
  ```

- **Продвижение плагина** (делает сама сессия по контракту, либо вы руками):

  ```sh
  cd /path/to/project/.dsh && pnpm add <имя>@<версия>
  ```

  (для плагинов не с npmjs добавьте `--registry <URL из листинга>`) и в
  `.dsh/cordis.patch.yml` вместо `[]`:

  ```yaml
  - insert:
      - id: tool-<любой-id>
        name: './node_modules/<имя>/lib/index.js'
  ```

  Путь обязан быть файл-относительным: голое имя модуля резолвится только из
  сессионных профилей.

## 8. Обновление тулкита

```sh
cd ~/tools/dsh-freehand && git pull
scripts/setup.sh
```

Симлинк `plugins` подхватывает новые версии плагинов автоматически; патчи
профилей перезаписываются из пресетов (правки сеялки сохраните заранее или
используйте `FREEHAND_DSH_KEEP_PATCH=1`).
