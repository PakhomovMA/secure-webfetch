# Исследование через ZeroClaw и SearXNG

Статус на 1 января 2027 года — отдельный эксперимент для Linux ARM64 на Docker Desktop. Для известного URL остаётся основной путь [v0.3](architecture.md). Новый путь нужен, когда из публичной темы надо получить подтверждённые выдержки. Он не меняет права `dmz-reader`, не использует домашний ZeroClaw и не читает настройки провайдеров OpenCode.

## Выбор модели без пересборки

Если образы уже установлены, выполните `make provider` один раз. Для сборки нужен Rust 1.96+ с Cargo и Xcode Command Line Tools на Mac. Повторная сборка при смене провайдера не нужна. Команда `scripts/research --public --check` создаёт приватную конфигурацию при первом запуске, затем проверяет её штатным загрузчиком ZeroClaw. Она показывает выбранный маршрут без сетевого вызова модели. Доступность API, ключ и квота проверяются только при обращении.

Рабочий файл — `.runtime/zeroclaw/config.toml` с правами 0600 в каталоге 0700. [Шаблон](../config/research-model.toml) содержит четыре примера без секретов. При обновлении существующий файл сохраняется. Модель меняется одним полем на следующую задачу, включая запросы к работающему брокеру. Начатая задача сохраняет прежний провайдер. Перезапуск нужен при изменении окружения процесса.

```toml
[agents.research]
model_provider = "ollama.local"
```

| Значение model_provider | Слот в шаблоне |
| --- | --- |
| `ollama.local` | Локальная Ollama, по умолчанию qwen3:14b |
| `moonshot.flash` | Kimi K3.2 Flash, endpoint code, с явной идентификацией ZeroClaw |
| `deepseek.docs` | DeepSeek V4.1 Flash, API ID `deepseek-flash` на дату [сравнения](../eval/cloud-comparison.md) |
| `openai.docs` | OpenAI Responses. Для Chat Completions выбрать wire_api = "chat_completions" |

Для другого поддерживаемого семейства добавьте `[providers.models.<family>.<alias>]` согласно [справочнику ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/docs/book/src/providers/configuration.md). Укажите точное имя модели и max_tokens от 1 до 1024. Нужны нативные вызовы инструментов, поддержка ограниченного вызова chat_with_attempt_budget и отчёт о токенах. Для совместимого custom endpoint могут понадобиться `uri` и `native_tools = true`. Адреса и настройки провайдера доверены оператору.

Если установлен ZeroClaw CLI соответствующей версии, можно воспользоваться его штатными командами вместо ручной правки. Первая команда запрашивает секрет скрыто. Значение ключа не пишите в командной строке, проекте или чате.

```sh
dir="$PWD/.runtime/zeroclaw"
zeroclaw --config-dir "$dir" config set providers.models.moonshot.flash.api_key
zeroclaw --config-dir "$dir" config set agents.research.model_provider moonshot.flash --no-interactive
scripts/research --public --check
scripts/research --public "JavaScript Array map"
```

Для возврата выполните `zeroclaw --config-dir "$PWD/.runtime/zeroclaw" config set agents.research.model_provider ollama.local --no-interactive`. Альтернативно можно передать секрет через штатную переменную вида `ZEROCLAW_providers__models__moonshot__flash__api_key` из менеджера секретов до запуска оператора. В процессе провайдера разрешены только переопределения ZeroClaw для моделей. Не монтируйте этот каталог в контейнеры. Внешней модели доступны тема, URL и фрагменты. Использование API может быть платным.

Фабрика читает собственное хранилище ZeroClaw. Автоматического импорта или синхронизации с другими установками нет. При ротации исходных ключей обновите копии в закрытом каталоге исследования. Для Kimi Code сохраните extra_headers с собственным User-Agent. [Устройство фабрики](../eval/native-provider.md) · [Живая проверка Kimi и DeepSeek](../eval/cloud-comparison.md)

Для переключения между уже настроенными профилями достаточно одной команды из корня проекта.

```sh
zeroclaw --config-dir "$PWD/.runtime/zeroclaw" config set agents.research.model_provider deepseek.docs --no-interactive
zeroclaw --config-dir "$PWD/.runtime/zeroclaw" config set agents.research.model_provider moonshot.flash --no-interactive
```

Первая строка выбирает DeepSeek, вторая возвращает Kimi. Запускайте нужную строку. Для проверки используйте `scripts/research --public --check`. В выбранном облачном профиле провайдер получит тему, URL и фрагменты страниц. Учитывается квота подписки или тарифицируемый расход. Флаг --kimi из старой реализации больше не используется.

Родительский OpenCode — самостоятельный клиент со своим профилем. Его модель независима от модели исследователя. Шаблон запускающего скрипта использует локальный loopback. Для произвольной модели родителя подключите `scripts/research-mcp --public` в обычной конфигурации OpenCode.

## Поиск по реальным документам

На этой машине достаточно одной команды из корня проекта.

```sh
scripts/research --public "JavaScript Array map"
```

Для серии вопросов запустите `scripts/research --public` без темы. После сообщения о готовности в другом терминале можно вызывать тот же CLI с темой или `scripts/research-opencode "Docker multi stage builds"`. Для итеративного поиска доступен `scripts/research --public --deep "Python contextlib contextmanager"`. CLI выводит выдержки, OpenCode формулирует ответ. Ctrl-C в первом терминале удалит временные контейнеры и сокеты. Разовый вызов сам поднимает и останавливает свой стек. При уже работающем брокере он использует текущий стек. Рабочий каталог и домашний ZeroClaw не передаются дочернему агенту.

Для локальной конфигурации ключи не нужны. [Локальный API Ollama](https://docs.ollama.com/api/authentication) работает через 127.0.0.1:11434 с установленной qwen3:14b. [SearXNG](https://docs.searxng.org/dev/search_api.html) запускается без публикации порта. Его внутренний секрет генерируется при старте. Отдельная пара сертификатов для DMZ создаётся при первичной настройке. Команда `scripts/research --public --check` проверяет локальные компоненты без обращения к движкам. Если ZeroClaw уже собран, для обновления поискового образа достаточно `make search-image`.

**Что покидает Mac.** Поисковые слова получает SearXNG и передаёт внешним провайдерам Yahoo, Mwmbl и MDN. При чтении документа сайт видит запрос страницы. При выборе облачной модели фрагменты документов также передаются её провайдеру. Используйте публичные вопросы. Отправка запроса на внешний поиск означает согласие раскрыть эти слова, включая слова уточнений. Локальный Ollama должен быть доверенным. Модель OpenCode и исследователь могут повторно загружать веса с разным размером контекста.

**Доступ к сайтам.** Для личной сети исходный [набор из 13 доменов](../config/research-public.json) копируется один раз в `.runtime/research-public/policy/policy.json`. Изменения в рабочей политике сохраняются. Для настройки остановите брокер, измените копию, затем выполните проверку и запустите заново. При наличии сохранённой конфигурации scripts/proxy применяются её политика и обязательный CONNECT upstream, без добавления доменов. При системном прокси, PAC или proxy-переменных без настроенного экземпляра прямой режим блокируется. Для корпоративной сети сначала настройте [операторский прокси](operator-proxy.md). Остановите исследовательский брокер перед сменой маршрута. Режим личной сети рассчитан на доверенный Mac без корпоративных маршрутов.

Стек использует compose.yaml, docker/proxy.yaml и docker/search.yaml. На хосте нет открытого CONNECT listener. Для поиска и чтения работают разные наборы туннелей, каждый со своим точным списком имён. [Прокси SearXNG](https://docs.searxng.org/admin/settings/settings_outgoing.html) может соединяться только с тремя адресатами поиска по HTTPS. Для документов действуют независимые проверки worker и gateway. В личном режиме оператор проверяет все DNS-ответы и соединяется с выбранным публичным IP на 443. В управляемой сети этот IP передаётся настроенному upstream. Фильтры IP применяются в обеих ветках. Доступ поиска к провайдеру ограничен по hostname, не по пути внутри TLS. HTTP API поиска доступен только через Docker stdio оператора.

Публичный OpenCode использует отдельный [шаблон](../research/public/opencode.json). Запускающий скрипт создаёт временный проект, изолирует HOME и XDG, ограничивает сеть родителя loopback и сокетом брокера. Для подключения из другого проекта укажите абсолютную команду `scripts/research-mcp` с аргументом `--public`, протокол legacy и codemode false. Не выдавайте это право dmz-reader. [Результаты живых проверок](../eval/public-local.md).

## Офлайн-проверка после сборки

* `make research-demo` поднимает локальную DMZ и показывает ответ на тестовый запрос без модели.
* `make research-up` поднимает DMZ и оставляет брокер для OpenCode с локальной моделью ZeroClaw. В другом терминале выполните `cd research && opencode --standalone run --agent researcher 'transaction validation'`. У OpenCode свой провайдер и возможны расходы. Остановить брокер можно через Ctrl-C.
* Для одного запроса без OpenCode при работающей DMZ и остановленном брокере выполните `scripts/research --deep 'transaction validation plain'`. Временные сервисы поиска и агента остановятся самостоятельно. Для остановки общей DMZ выполните `make dev-down`.
* `scripts/research --check` проверяет окружение и показывает список разрешённых сайтов. Добавьте `--demo` для режима без модели или `--public` для внешних сервисов. Проверка не расходует токены и не выполняет поиск. Наличие сокетов ещё не подтверждает авторизацию на сервере.

Тестовый индекс содержит фиксированные страницы о транзакциях и контрольные примеры. Другие вопросы в этом режиме не дают достоверных ответов. Для интернета нужен явный выбор `--public`. Результат MCP сообщает профиль, сколько адресов пропущено и сколько из них вне списка сайтов. При отказе проверьте `code` и `message`. Например, NO_APPROVED_RESULTS означает отсутствие разрешённых кандидатов, SEARCH_UNAVAILABLE означает проблему с поисковым сервисом.

## Границы и выбор архитектуры

```mermaid
flowchart LR
  O[OpenCode researcher] -->|stdio MCP| A[research.mcp]
  A -->|private Unix socket| B[research.broker]
  B <-->|stdin and stdout| Z[Disposable ZeroClaw kernel]
  B -->|POST search| S[SearXNG service]
  B <-->|private stdio| N[Host zeroclaw-providers]
  N -->|native ModelProvider| L[Configured model]
  B -->|loopback mTLS| W[DMZ ingress and worker]
  W --> G[Single-hop gateway]
  G -->|authorized TLS| D[Document]
  W --> P[Disposable parser]
```

ZeroClaw ведёт цикл вызовов. Реализация ModelProvider отправляет сигнал о ходе и проверяет фактический каталог. Брокер восстанавливает контекст модели из темы и уже выполненных операций. Системный промпт ZeroClaw, cwd, память, история чата, заголовки и произвольный текст контейнера туда не попадают. Модель выбирает запрос, документы, уточнения и номера фрагментов. Брокер разрешает только один ожидаемый вызов с теми же аргументами. Фрагменты и ссылки подставляются из проверенных ответов worker. OpenCode получает доказательства для синтеза. Свободный текст модели и придуманные ссылки не входят в контракт.

| Вариант | Вывод |
| --- | --- |
| Заменить DMZ штатными web tools ZeroClaw | [web_fetch](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-tools/src/web_fetch.rs#L319-L475) уже проверяет и закрепляет адрес каждого перехода. Но тогда сам агент получает сеть и обработку страницы, а независимую авторизацию, живой отзыв, одноразовый parser и общие лимиты пришлось бы переносить. |
| Оставить fetch и включить штатный поиск | [search_searxng](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-tools/src/web_search_tool.rs#L2699-L2760) использует reqwest, GET с текстом в URL и форматирует строки. У нас POST, отдельный канал, фильтрация до показа ссылок и запрет произвольного запроса после чтения. |
| Подключить kernel как библиотеку | Выбрано. Два Tool, ModelProvider, NoneMemory, NoopObserver, без канала доставки. Сохраняются текущие DNS, TLS, политика, parser, backoff и singleflight. Цена — дополнительный доверенный код брокера и сборка Rust. |

### Что именно проверено в upstream

Зафиксирован [master db1b7513](https://github.com/zeroclaw-labs/zeroclaw/tree/db1b7513a2eccb3c4999750781be02cb9cd0e615), отличный от тега v0.9.1 (3dfe4a2). [Контракт композиции](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/docs/book/src/architecture/runtime-composition.md) ещё развивается. Образец upstream — [публичный consumer](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/tests/fixtures/runtime-composition-consumer/src/lib.rs). Временное дерево сборки получает только новый bin target. Правок библиотек и собственного форка нет.

* [RiskProfileConfig](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-config/src/schema.rs#L17970-L18002) трактует пустой allowlist как отсутствие ограничения и описывает исключения для MCP. Поэтому не собираем штатный реестр. В [SuppliedOnly](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/tools/scoped.rs#L800-L854) пересекаются security policy, поимённый список запуска и ограничения контекста. После этого происходит ранний возврат без discovery. Каталог проверяют обе стороны.
* [Подготовка вызова](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/agent/turn/call_prep.rs) включает hooks, сброс runtime approval, gate и контроль повторов. [Gate](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/agent/turn/approval_gate.rs) допускает отсутствие менеджера. Интерактивное подтверждение не является границей защиты. Работают запрет иных capabilities, проверка аргументов у оператора и ограничения Docker.
* [MCP в ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/docs/book/src/tools/mcp.md) предоставляет клиент, отдельный config_control управляет настройками. [Константа протокола](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-tools/src/mcp_protocol.rs) равна 2024-11-05. [A2A](https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-a2a/src/lib.rs) поддерживает wire v1.0, discovery и вызов через gateway, без полноценного task store и streaming. Для отдельного [CancelTask](https://a2a-protocol.org/latest/specification/) нужен владелец задач. Дополнительный HTTP gateway и pairing здесь не нужны.
* Используем тот же FastMCP из lockfile версии 1.30.0, новый обработчик одного метода и штатный [локальный клиент OpenCode](https://opencode.ai/docs/mcp-servers/#protocol-version). SDK handshake в тесте — 2025-11-25. Явный legacy исключает probing. Совместимость с [новым stateless MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28) не заявлена. Сеансы MCP не делят состояние агента.

## Сборка и запуск

Из корня исходников на Apple Silicon с Docker Desktop, uv, Make, Git и OpenCode v2. Для сборки нужны доступ к GitHub, Cargo, Alpine и registry, до 4 CPU и 7 GiB для build-контейнера. Во время запуска загрузки образов отключены.

```sh
make prepare
make research-images
make research-demo
```

В демо ответы модели заданы детерминированно. Реальные ZeroClaw, SearXNG с локальным движком, DMZ и TLS работают без внешней сети. Для проверок есть `make research-test` и `make research-report`. [Результаты и методика](../eval/zeroclaw.md). Автоматический тест OpenCode использует loopback-модель, временный HOME и sandbox-exec. Конфигурация [opencode.json](../research/opencode.json) предназначена для отдельного каталога. При переносе заменить путь к скрипту абсолютным. Не добавлять разрешение на новый сервер текущему dmz-reader.

Для проверки локальной LLM выполнить `make research-up`. Требуется уже загруженная `qwen3:14b` в локальном Ollama на 127.0.0.1:11434. В другом терминале выполнить `scripts/run -m research.evaluate`. Передаются только синтетические данные. Модель использует около 10 GB и освобождается после минуты простоя. Этот режим предназначен для изолированных тестов, локальный сервис не аутентифицируется. Поиск остаётся в fixture.

### Управляемый поиск

Параметр `--managed` использует [proxy-инсталляцию](operator-proxy.md) и предоставленный оператором searxng.sock с searxng.key (0600). Шлюз принимает POST /search с q, format=json и pageno=1. Внешний TLS и ограничения egress за шлюзом контролирует оператор. Модель выбирается тем же config.toml. Старые llm.sock и llm.key больше не используются.

```sh
scripts/research --managed --check
scripts/research --managed
```

CLI подставит `.runtime/proxy-operator` и прочитает сохранённый порт из instance.json. DMZ_CONFIG_DIR и DMZ_PORT переопределяют эти значения. В MCP задать тот же абсолютный DMZ_CONFIG_DIR. Для первого прогона использовать только публичную тему с известным источником из allowlist. Проверить отказ и отзыв политики до допуска рабочих запросов. Отсутствие результата не расширяет политику. Внешние обращения проходят через серверы, которые могут видеть темы и выдержки. Фильтр слов не распознаёт произвольные секреты.

## Контракт и эксплуатация

`research({"task":"transaction validation","mode":"quick"})` принимает публичный вопрос до 32 слов и 240 знаков. Поддерживаются, например, C++, C#, .NET и Python 3.14. Кавычки и вопросительные знаки нормализуются. Отдельных question, URL, истории, файлов и произвольных полей нет. Для точного URL использовать прежний secure_fetch. Аргументы CLI могут сохраняться в истории терминала.

| Предел на задачу | quick | deep |
| --- | ---: | ---: |
| Поиски / чтения | 1 / 1 | 2 / 4 |
| Обращения к модели | 3 | 7 |
| Время задачи с запуском агента | 45 с, с локальным публичным поиском 90 с | 90 с |

Внешний deadline MCP 100 с. Две одновременные задачи на один broker. Заявка сверх лимита получает BUSY. Перед инференсом учитываются байты контекста плюс резерв 2048, после — reported usage. В шаблоне задано 768 выходных токенов на ход, 32000 учтённых суммарно. Это локальная отсечка, биллинг и точный лимит до исполнения гарантирует только backend. В scripted режиме usage синтетический. До 128 KiB на ответ поиска, 20 проверяемых результатов и 6 новых ссылок за поиск. Для публичного поиска worker возвращает до 24 000 символов, для fixture до 2400. Из них для модели отбираются максимум четыре фрагмента по 600 символов. Возврат до четырёх фрагментов по 600 символов, с признаком усечения, URL, цепочкой переходов, политикой и ID. Хеш относится к полному полученному DMZ-тексту до разбиения. Показывать как plaintext, без Markdown, автопереходов и загрузки ресурсов.

Запросы к SearXNG составляются только из подмножества исходных слов в исходном порядке. Сниппеты не попадают в контекст. Непригодные URL отбрасываются до вызова fetch. Отказ fetch завершает задачу. Брокер проверяет версию перед шагами и выдачей. При разрыве MCP отменяется HTTP-запрос, закрывается stdin, при зависании удаляется конкретный контейнер. Для общей singleflight отмена origin происходит при уходе последнего подписчика. Уже выполненный внешний запрос отменить невозможно.

Журнал stderr содержит ID, код, время, число вызовов и показатели процесса. Коды INVALID_TASK, INVALID_STEP, NO_EVIDENCE, LIMIT и UNAVAILABLE означают соответственно ошибку темы, нарушение протокола, отсутствие доказательств, превышение бюджета и недоступность зависимости. Коды worker проходят без замены. При инциденте остановить брокер, проверить `docker ps --filter ancestor=dmz-research:db1b751`, удалить лишь подтверждённые зависшие контейнеры оператора, отозвать отдельные ключи. После аварийного SIGKILL проверить остаточные socket и fixture перед перезапуском. При необходимости остановить публичный proxy. Для отката вернуться к корневому профилю OpenCode и выполнить `make smoke` на обычном стеке. Изменения политики, миграция данных и переустановка v0.3 не требуются.

В режиме deep модель может прочитать несколько страниц и выбрать фрагменты только из одной. Если в другом прочитанном документе есть фрагмент с минимум двумя терминами темы, брокер может выделить ему одно из четырёх мест. Поле selection различает model и topic_match. Последнее означает только совпадение терминов. Проверяйте смысл и независимость источников отдельно.
