# Подключение к рабочему проекту

Для [профиля ZeroClaw](docs/zeroclaw.md) нужна рабочая копия исходников. Текущий ZIP и команда `scripts/connect` продолжают устанавливать основной reader. Для живого поиска с уже собранным ZeroClaw выполните `make search-image provider`, проверьте `scripts/research --public --check` и выполните `scripts/research --public "Docker multi stage builds"`. Для нового Mac сначала нужны `make prepare`, `make research-images` и Rust 1.96+ на хосте. С локальной моделью Ollama qwen3:14b облачные ключи не нужны. Провайдер задаётся в `.runtime/zeroclaw/config.toml`.

Если прокси-экземпляр уже настроен, из каталога комплекта выполни:

```sh
./scripts/connect "/путь/к/проекту" --proxy
```

**На новом Mac с Apple Silicon** распакуй ZIP в постоянный каталог. Комплект содержит OpenCode v2. При наличии установленной v2 используется она. Запусти Docker Desktop. Из корня комплекта выполни две команды, подставив адрес штатного прокси, URL документа и каталог проекта:

```sh
./scripts/install-offline
./scripts/proxy up --proxy http://proxy.example.org:8080 \
  --allow https://docs.example.org/guide/ --project "/путь/к/проекту"
```

При TLS-инспекции добавь к `proxy up` аргумент `--ca /путь/к/цепочке.pem`. Обе команды можно повторять. Установщик проверяет файлы и MCP автоматически. Для выбора модели добавь к `connect` или `proxy up` аргумент `--model provider/model`.

В новой сессии OpenCode попроси: **«Через secure-research прочитай URL и ответь на мой вопрос»**. Для нового источника выполни `./scripts/proxy allow 'https://docs.example.org/guide/'`. Разрешение действует на точное имя хоста.

Для локальной работы с тестовыми страницами достаточно `./scripts/install-offline --project "/путь/к/проекту"`. [Параметры прокси и диагностика](docs/operator-proxy.md)
