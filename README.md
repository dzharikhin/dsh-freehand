# dsh-freehand — пошаговая настройка

Настройка превращает обычный `dsh` в изолированные расширяемые сессии
(FreeHand-окружение, маркетплейс плагинов, роутер сессий). После неё вы
запускаете **сам dsh**, без обёрток, и ничего не пишете в `~/.dsh`.

## 0. Требования

- [dsh](https://github.com/deepseek-ai/deepseek-harness) на PATH
  (`npm i -g @deepseek-ai/dsh`), 0.3.0-rc.4 или новее
- pnpm на PATH (`npm i -g pnpm`) — нужен для установки плагинов
- настроенные провайдеры в `~/.dsh/cordis.patch.yml` — **как у вас уже
  настроено** (шаг 3); тулкит не управляет списком провайдеров и не пишет в
  `~/.dsh` вообще
- git (для клонирования)

## 1. Перейдите в корневую папку вашего проекта

```sh
cd /path/to/project
```

## 2. Склонируйте репозиторий dsh-freehand в папку `.dsh`

```sh
git clone git@github.com:dzharikhin/dsh-freehand.git .dsh
```

Клон = вся конфигурация проекта: пресет с контрактом (`cordis.patch.yml`),
плагины (`plugins/`), skills (`skills/`), патч рута (`root.patch.yml`).
Проектный `.gitignore` дополните строкой `.dsh/` — вложенный git-репозиторий
не должен попадать в ваш репозиторий.

## 3. Запустите

```sh
dsh acp --patch .dsh/root.patch.yml
```

Это команда для AgentDock (или любого ACP v1-клиента) в поле «агент», и та же
команда работает из терминала: процесс становится роутером сессий. При первом
запуске dsh сам создаст свой штатный профиль `acp` в `~/.dsh/profiles/` — это
нативное поведение dsh, тулкит туда ничего не ставит.

Каждая сессия (в редакторе или через CLI, см. шаг 5) — отдельный дочерний
процесс dsh со своим профилем и своим состоянием в `.dsh/state/`: плагин,
установленный в одной сессии, невидим для остальных, а `~/.dsh` не получает
ничего, кроме нативного рантайм-состояния самого dsh.

## Провайдеры и модель — в вашем `~/.dsh`

Роутер передаёт каждой сессии ваш домашний слой `~/.dsh/cordis.patch.yml`
**до** пресета клона, так что пресет не спорит с вашей конфигурацией. Минимальный
пример для zai (ключ `ZAI_TOKEN` берётся из окружения процесса dsh):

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

## 4. Расширение тулинга

Каждая сессия получает контракт в системном промпте (персона из
`.dsh/cordis.patch.yml`): сессия сама умеет ставить плагины и продвигать их.

- **Сессия** (только этот процесс): агент ставит плагин через
  `plugin_manager` — больше нигде не видно.
- **Проект** (все будущие сессии): «продвижение» — агент выполняет
  `cd .dsh && pnpm add <имя>@<версия>` (для плагинов не с npmjs —
  `--registry <URL из листинга>`) и дописывает имя пакета в
  `.dsh/promoted.txt` (одна строка — одно имя). Роутер сам превращает список
  в конфиг-строки: новые сессии получают плагин на старте, живые — через
  HMR. YAML руками не пишется; опечатка в имени просто игнорируется
  (видно в логе рута), а не ломает конфиг. Список можно закоммитить.
- **Skills — файлы**: `.dsh/skills/<имя>/SKILL.md`; сессия сама их читает,
  когда задача подходит.

## 5. CLI-управление

Роутер поднимает HTTP API на unix-сокете; путь записан в
`.dsh/state/root.sock`. Управление из терминала — обычным curl:

```sh
SOCK=$(cat .dsh/state/root.sock)

curl --unix-socket "$SOCK" http://localhost/status                  # жив ли рут
curl --unix-socket "$SOCK" -d '{}' http://localhost/sessions/new    # создать сессию
curl --unix-socket "$SOCK" -d '{"sessionId":"…","text":"задача"}' \
  --max-time 900 http://localhost/sessions/send                     # один ход: ответ + вызовы тулов
curl --unix-socket "$SOCK" http://localhost/sessions                # все сессии
curl --unix-socket "$SOCK" "http://localhost/sessions/logs?sessionId=…"  # хвост лога (там и [meter])
curl --unix-socket "$SOCK" -d '{"sessionId":"…"}' http://localhost/sessions/close
```

Логи сессий лежат в `.dsh/state/logs/`; durable-стор — `.dsh/state/sessions/`.

## 6. Обновление тулкита

```sh
cd <project>/.dsh && git pull
```

Свои правки (промоушены в `cordis.patch.yml`, `package.json`) при конфликтах
приоритетны — разрешите merge руками. Роутер перезапустите: плагины подхватятся
новые.

## 7. Миграция со старой схемы (до v2)

Старая схема писала профили и симлинки в `~/.dsh`. Удалите её артефакты:

```sh
rm -rf ~/.dsh/profiles/dsh-freehand ~/.dsh/profiles/dsh-freehand-root
```

Старые проекты: перенесите состояние и пересоздайте клон:

```sh
cd /path/to/project && mv .dsh /tmp/old-dsh
git clone git@github.com:dzharikhin/dsh-freehand.git .dsh
mv /tmp/old-dsh/state .dsh/state
```

(контракт теперь в персоне сессии, а не в `AGENTS.md` — управляемый блок из
проектного `AGENTS.md` можно удалить руками).

## 8. Если что-то не так

- `profile "acp" does not exist` не должно появляться: shipped-профиль
  создаётся сам. Если файловая система помешала — `rm -rf ~/.dsh/profiles/acp`
  и перезапуск.
- Рут не поднялся: смотрите stderr процесса (он же лог рута).
- Сессия упала в старте: смотрите `.dsh/state/logs/sess-*.log` — там же
  `[meter]`-строки и логи компакшена.
- Сокет занят другим рутом: у каждого проекта свой путь
  (`dsh-freehand-<hash>.sock`); столкновение возможно только для двух рутов
  одного и того же клона — это и есть защита от дублей.
- Рут завершается вместе со своим stdin (так устроено ACP-приложение dsh):
  терминал и AgentDock держат его открытым. Запуск «в фоне» без клиента
  требует открытого stdin, например: `tail -f /dev/null | dsh acp
  --patch .dsh/root.patch.yml &`.
