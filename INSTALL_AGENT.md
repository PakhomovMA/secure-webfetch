# Подключение к рабочему проекту

На Mac с Apple Silicon установи Docker Desktop с Compose, `uv`, Make и OpenCode v2. Запусти Docker Desktop. Выполняй команды из корня репозитория.

Для проверки на локальных тестовых страницах подними стек и подключи проект.

```sh
make dev-up
./scripts/connect "/путь/к/проекту"
```

Для чтения через рабочий прокси установи Xcode Command Line Tools для сборки нативной библиотеки. Подготовь окружение и образы, затем укажи адрес прокси, разрешённый URL и каталог проекта.

```sh
make prepare
./scripts/proxy up --proxy http://proxy.example.org:8080 \
  --allow https://docs.example.org/guide/ --project "/путь/к/проекту"
```

При TLS-инспекции добавь к `proxy up` аргумент `--ca /путь/к/цепочке.pem`. Если прокси-экземпляр уже работает, подключи другой проект командой `./scripts/connect "/путь/к/проекту" --proxy`. Для выбора модели добавь к `connect` или `proxy up` аргумент `--model provider/model`.

В новой сессии OpenCode попроси: **«Через secure-research прочитай URL и ответь на мой вопрос»**. Для нового источника выполни `./scripts/proxy allow 'https://docs.example.org/guide/'`. Разрешение действует на точное имя хоста.

Для исследования по теме выполни `make prepare` и `make research-images`. Сборка хостового провайдера требует Rust 1.96+ с Cargo и Xcode Command Line Tools. Порядок запуска и настройку модели описывает [руководство ZeroClaw](docs/zeroclaw.md).
