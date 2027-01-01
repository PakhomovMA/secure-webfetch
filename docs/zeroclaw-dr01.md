# DR-01 · Память, делегирование и бюджеты ZeroClaw

Для DR-02 состояние исследования и реестр доказательств остаются в оперативной памяти брокера с отдельным экземпляром на задачу. ZeroClaw сохраняет текущие `MemorySource → NoneMemory` и supplied-only `ToolSource`. Для DR-07 исполнителя по-прежнему создаёт брокер в отдельном контейнере с действующими ограничениями DMZ. Нативные `delegate` и `spawn_subagent` не включаем.

## Ревизии

Проверка 2 января 2027 г. Репозиторий Secure Webfetch на момент начала — `713445e44f1a606c9c6afbfd8cd17231c9c4777e`. Обе ревизии ZeroClaw получены по точным SHA. Текущий SHA получен через GitHub по `HEAD`.

| Срез | Коммит | SHA-256 Cargo.lock |
|---|---|---|
| Исходная сборка Secure Webfetch | [db1b7513a2eccb3c4999750781be02cb9cd0e615][pinned] | `c09f93fc9ea1b100316bae63fa0637193628d1d78d4f9bc00d7b9ffe4c5daad3` |
| Текущий upstream в момент проверки | [cc9824722f79856addcd65b94867b2ca4470bb93][head] | `c54a0fadbc6be27ad1f8574b5cad09e03be42cf6f0452b1210b937fdc37a1c7b` |

Исходники исследованных модулей kernel и memory побайтово совпадают между двумя SHA. Определения режимов delegate и поля лимитов runtime profile также совпадают. Ссылки на оба среза привязаны к коммитам. В workspace в целом есть изменения, включая разные lock-файлы. Результат сравнения относится к перечисленным механизмам.

## API и границы

| Механизм | Контракт и граница доверия | Решение |
|---|---|---|
| `MemorySource` | `memory(&MemoryRequest { config, agent_alias }) → Arc<dyn Memory>`. Один alias в одной конфигурации должен получить доступ к тому же хранилищу. Запрос не несёт ID исследования. Доверенный поставщик выбирает backend. [Pinned][p-source] · [upstream][h-source] | Использовать текущее внедрение `NoneMemory`. Брокер создаёт отдельное состояние задачи и сам проверяет ID доказательств. |
| `NoneMemory` | `store` сообщает успех без сохранения. `get`, `recall`, `list` пусты, `count` равен нулю. Это свойства backend памяти. В общей конфигурации отдельно существуют история сессии, кеш ответов и аудит. [Pinned][p-none] · [upstream][h-none] · [аудит и фабрика][p-factory] | Сохранить прямую конструкцию `NoneMemory` в исследовательском агенте вместе с отключёнными autosave и response cache. Удалять состояние брокера при завершении, ошибке и отмене. |
| `AgentScopedMemory` | `new / new_with_grants` фиксируют UUID владельца и разрешённых соседей. Запись получает UUID владельца, чтение проверяет attribution и категории, удаление ограничено владельцем. Свой alias всегда доступен, поэтому несколько исследований под тем же alias не разделены этим wrapper. Доверенный код с исходным backend остаётся вне scope wrapper. [Pinned][p-scoped-memory] · [upstream][h-scoped-memory] | Отложить. Для DR-02 нужен отдельный ID и жизненный цикл исследования. Доступ через общую память по alias не вводить. |
| SQLite | `SqliteMemory::new / new_named`, таблица `agents` для UUID и `memories.agent_id` для строк. `create_memory_for_agent` строит scoped handle над общим хранилищем. `purge_session_for_agent` удаляет строки указанной сессии и владельца. Логическое удаление не подтверждает стирание данных из файлов SQLite, WAL или резервных копий. [Pinned][p-sqlite] · [upstream][h-sqlite] · [фабрика][p-factory] | DR-02 хранит данные в RAM. Для возобновления в DR-08 отдельно оценить хранилище с областью исследования, проверкой владельца, TTL и удалением. |
| `delegate` | `DelegateTool` разрешает настроенную цель по политике и профилю. `bounded` ограничивает агентную цель доступными инструментами вызывающего и передаёт общий бюджет поддержанным foreground-переходам. `independent` использует собственную политику цели. Выбор bounded-реестра опирается на родительский набор и выбранную схему сборки. Фоновая работа имеет собственный жизненный цикл. API сам по себе не создаёт DMZ-контейнер. [Pinned][p-delegate] · [upstream][h-delegate] · [режимы][p-modes] | Оставить выключенным. При необходимости брокер выставляет отдельные capabilities и выдаёт только ID разрешённых источников каждой задаче. |
| `spawn_subagent` | `SpawnSubagentTool::with_capabilities` связывает provider, memory, tools и principal. `SubAgentSpawn::build` проверяет сужение списка alias и часть полей policy, включая workspace и команды. Дочерний ход наследует identity и workspace, получает отдельную историю и лимит глубины 1. Связанная версия выполняет `run_with_capabilities` внутри текущего процесса. Конфигурация может содержать явно разрешённые маршруты модели. [Pinned][p-spawn] · [upstream][h-spawn] · [контекст ребёнка][p-subagent] | Оставить выключенным в рабочем агенте. Отдельная история полезна для экспериментов, а изоляцию процесса и сети обеспечивает запуск брокером. |
| Scoped registry | `ToolSource::native_recipe → None` выбирает supplied-only. `ScopedToolRegistry::assemble_prepared` применяет политику, область вызывающего и фильтр контекста к поставленным объектам. `Some(recipe)` включает отдельную ветку совместимости с native tools. Native Rust `ToolSource` остаётся доверенным кодом. [Pinned][p-tool-source] · [upstream][h-tool-source] · [сборка][p-registry] · [сборка upstream][h-registry] | Сохранить supplied-only и два инструмента. Дополнительно проверять аргументы и выданные ID в брокере. |
| Execution budgets | `max_tool_iterations` ограничивает один цикл. Опциональный `max_execution_tree_iterations` использует общий атомарный `ExecutionTreeBudget` в поддерживаемых вложенных foreground-вызовах. Детям недоступен последний слот root. Таймаут `spawn_subagent` берётся из профиля или `delegate.agentic_timeout_secs`. Для суточного бюджета стоимости существует отдельный учёт. [Pinned][p-budget] · [upstream][h-budget] · [подключение бюджета][p-loop] · [таймаут][p-timeout] | Сохранить локальный предел цикла. Общий предел брокера остаётся обязательным для времени, модели, fetch и параллельных контейнеров. Предел итераций — дополнительная проверка внутри одного процесса. |

## Офлайн-проверка

Проверка запускает настоящий `SpawnSubagentTool` с внедрёнными provider, memory и supplied-only registry. Provider выдаёт заранее заданные tool calls. Разрешённый `read_result(0)` возвращает синтетический фрагмент. Отказ проверяется по сообщению реального tool loop и имени инструмента. Отдельно проверяются отказ внешнего workspace и расширения списка alias, чтение и удаление строки другой области SQLite, очистка собственной сессии и последняя итерация root. Эксперимент ограничен нативным spawn с внедрёнными зависимостями и отдельной проверкой памяти. [Исходник проверки](../eval/dr01/probe.rs)

### Наблюдения

- На обеих ревизиях дочерний `ToolRequest` сохранил путь workspace родителя и PID вызывающего процесса. Фактический каталог модели состоял только из `read_result`. Модель получила синтетический фрагмент после чтения по индексу. Ответы на `shell`, `file_read`, `file_write`, `memory_recall` и вложенный `spawn_subagent` содержали `Unknown tool` и имя отклонённого инструмента.
- Вторая дочерняя задача не получила маркер первого запроса или его результат. `NoneMemory` после `store` вернул пустые `get`, `recall` и `count = 0`. У scoped SQLite собственная строка была доступна, соседняя не выдавалась через `get` и `recall`. Её удаление отклонено. `purge_session` удалил одну собственную строку, соседняя сохранилась.
- Builder отклонил выход workspace и расширение списка alias. Проверка `ensure_no_escalation_beyond` не покрывает поля списков инструментов. Публичный для модели инструмент использует родительскую policy, а `SubAgentOverrides` остаётся внутренним API. Для решения о допуске инструментов используем проверку фактического реестра. [Проверка policy][p-policy]
- В тесте `ExecutionTreeBudget::root(2)` ребёнок израсходовал одну итерацию, второй запрос ребёнка отклонён, root получил `FinalCompletion`. Связь между выделенными контейнерами учитывает брокер.
- После проверки временный workspace удалён. Версии стенда — macOS 26.6.2 arm64, rustc 1.99.1 и Cargo 1.99.1. Использовалась сборка `--offline --locked --no-default-features`, запуск под macOS sandbox с запрещённым сетевым выходом. Скриптовая модель и синтетические данные позволили проверить маршрутизацию и ограничения без вызовов провайдера.
- Вывод прогонов совпал побайтово. `rustfmt --check` для probe и `cargo clippy --no-deps -- -D warnings` для его цели на текущем upstream прошли.

Для опыта требуется macOS, Rust и локальный sandbox-exec. Сеть для получения двух исходных ревизий и подготовки зависимостей отделена от сборки и запуска. Используется стандартный Rust toolchain на хосте. Производственные образы, сертификаты и конфигурации не участвуют.

```bash
(
  set -euo pipefail
  project_dir=$PWD
  dr01_dir=$(mktemp -d /tmp/dr01.XXXXXXXX)
  trap 'rm -r "$dr01_dir"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  mkdir "$dr01_dir"/{cargo,target,scratch,home}
  export CARGO_HOME="$dr01_dir/cargo"
  export CARGO_TARGET_DIR="$dr01_dir/target"
  export TMPDIR="$dr01_dir/scratch"
  git init -q "$dr01_dir/up"
  pinned=db1b7513a2eccb3c4999750781be02cb9cd0e615
  upstream=cc9824722f79856addcd65b94867b2ca4470bb93
  git -C "$dr01_dir/up" fetch --depth=1 https://github.com/zeroclaw-labs/zeroclaw "$pinned" "$upstream"
  for rev in "$pinned" "$upstream"; do
    git -C "$dr01_dir/up" checkout --detach "$rev"
    git -C "$dr01_dir/up" rev-parse HEAD
    shasum -a 256 "$dr01_dir/up/Cargo.lock"
    manifest="$dr01_dir/up/Cargo.toml"
    cargo fetch --manifest-path "$manifest" --locked --target aarch64-apple-darwin
    mkdir -p "$dr01_dir/up/crates/zeroclaw-kernel/src/bin"
    cp "$project_dir/eval/dr01/probe.rs" "$dr01_dir/up/crates/zeroclaw-kernel/src/bin/dr01_probe.rs"
    cargo build --manifest-path "$manifest" --locked --offline \
      -p zeroclaw-kernel --no-default-features --bin dr01_probe -j 4
    (cd "$dr01_dir/scratch"
      /usr/bin/env -i HOME="$dr01_dir/home" TMPDIR="$dr01_dir/scratch" PATH=/usr/bin:/bin \
        /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
        "$CARGO_TARGET_DIR/debug/dr01_probe") | tee "$dr01_dir/$rev.out"
  done
  cmp "$dr01_dir/$pinned.out" "$dr01_dir/$upstream.out"
)
```

[head]: https://github.com/zeroclaw-labs/zeroclaw/commit/cc9824722f79856addcd65b94867b2ca4470bb93
[pinned]: https://github.com/zeroclaw-labs/zeroclaw/commit/db1b7513a2eccb3c4999750781be02cb9cd0e615
[p-source]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/composition.rs#L432-L445
[h-source]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/composition.rs#L432-L445
[p-none]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-memory/src/none.rs#L28-L108
[h-none]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-memory/src/none.rs#L28-L108
[p-factory]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-memory/src/lib.rs#L1352-L1383
[p-scoped-memory]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-memory/src/agent_scoped.rs#L29-L114
[h-scoped-memory]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-memory/src/agent_scoped.rs#L29-L114
[p-sqlite]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-memory/src/sqlite.rs#L2550-L2588
[h-sqlite]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-memory/src/sqlite.rs#L2550-L2588
[p-delegate]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/tools/delegate.rs#L1807-L1875
[h-delegate]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/tools/delegate.rs#L1807-L1875
[p-modes]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-config/src/schema.rs#L5347-L5376
[p-spawn]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/tools/spawn_subagent.rs#L597-L656
[h-spawn]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/tools/spawn_subagent.rs#L597-L656
[p-subagent]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/subagent/mod.rs#L62-L132
[p-tool-source]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/composition.rs#L513-L544
[h-tool-source]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/composition.rs#L513-L544
[p-registry]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/tools/scoped.rs#L794-L838
[h-registry]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/tools/scoped.rs#L794-L838
[p-budget]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/agent/execution_tree_budget.rs#L32-L99
[h-budget]: https://github.com/zeroclaw-labs/zeroclaw/blob/cc9824722f79856addcd65b94867b2ca4470bb93/crates/zeroclaw-kernel/src/agent/execution_tree_budget.rs#L32-L99
[p-loop]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/agent/loop_.rs#L1304-L1323
[p-policy]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-config/src/policy.rs#L8003
[p-timeout]: https://github.com/zeroclaw-labs/zeroclaw/blob/db1b7513a2eccb3c4999750781be02cb9cd0e615/crates/zeroclaw-kernel/src/tools/spawn_subagent.rs#L296-L348
