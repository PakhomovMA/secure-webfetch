"""Operator entry point. The MCP client does not run this module."""

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path

import httpx
from pydantic import ValidationError

from dmz.contract import Denial
from dmz.local import client_context, config_dir, loopback_url
from dmz.policy import PolicyStore

from .broker import IMAGE, output, serve
from .contract import MESSAGES, Error, PlannedReport, Task, socket_path
from .mcp import delegate
from .native import BINARY, CONFIG, initialize, provider
from .online import ENGINES, online, prepare
from .turn import ManagedSearch, Stop, bounded


async def check(public, demo, local=False):
    problems = []
    root = config_dir()
    if local:
        print("Публичный поиск · SearXNG. Поисковые слова получат внешние сервисы.")
        print("Поиск — " + ", ".join(ENGINES))
    elif public:
        print("Публичный поиск через выделенные сервисы. Тему получат поиск и модель.")
    else:
        print(
            "Офлайн · тестовые документы · "
            + ("сценарий без LLM" if demo else "модель из конфигурации ZeroClaw")
        )
    try:
        if not (
            await output("context", "inspect", "--format={{.Endpoints.docker.Host}}")
        ).startswith(b"unix://"):
            raise Stop
        await output("info", "--format={{.OSType}}")
    except OSError, Stop, TimeoutError:
        problems.append("Запустите Docker Desktop и выберите локальный контекст.")
    else:
        images = [IMAGE] if public else [IMAGE, "dmz-searx:fixture"]
        if local:
            images += [
                "dmz-searx:public",
                "secure-retrieval-ingress:0.3",
                "secure-retrieval-runtime:0.3",
            ]
        for image in images:
            try:
                await output("image", "inspect", "--format={{.Id}}", image)
            except Stop:
                target = "prepare" if image.startswith("secure-") else "research-images"
                if image == "dmz-searx:public":
                    target = "search-image"
                problems.append(f"Нет образа {image}. Выполните make {target}.")
    try:
        policy = PolicyStore(root / "policy/policy.json", public_enabled=public).current()
        if policy.offline == public:
            raise ValueError
        print("Разрешённые сайты — " + ", ".join(sorted(policy.hosts)))
        async with httpx.AsyncClient(
            base_url=loopback_url(), verify=client_context(), trust_env=False, timeout=3
        ) as client:
            if not local:
                ready = json.loads(await bounded(client, "GET", "/ready", 512))
                if ready.get("policy_version") != policy.version:
                    raise ValueError
    except Denial, OSError, Stop, ValueError, httpx.HTTPError:
        problems.append(
            "Проверьте scripts/proxy up, DMZ_CONFIG_DIR и DMZ_PORT."
            if public
            else "Запустите тестовую DMZ командой make dev-up."
        )
    if public and not local:
        try:
            ManagedSearch(root)
            if not (root / "searxng.sock").is_socket():
                problems.append("Нет searxng.sock в каталоге оператора.")
        except Stop, OSError, ValueError:
            problems.append("Проверьте searxng.key с правами 0600.")
    if not demo:
        if not BINARY.is_file():
            problems.append("Выполните make provider для сборки нативного провайдера.")
        else:
            initialize()
            try:
                async with provider() as model:
                    print(f"Модель ZeroClaw — {model.model} · {CONFIG}")
                    print("Модель получает тему, ссылки и отобранные фрагменты.")
            except Stop:
                problems.append(MESSAGES["MODEL_CONFIG"])
    if problems:
        raise SystemExit("\n".join(problems))


async def main():
    parser = argparse.ArgumentParser(
        description="Поиск через ZeroClaw. По умолчанию модель ZeroClaw и тестовые документы."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true", help="живой поиск через SearXNG")
    mode.add_argument(
        "--managed", action="store_true", help="внешние сервисы с выделенными ключами"
    )
    mode.add_argument("--demo", action="store_true", help="тестовый сценарий без LLM")
    parser.add_argument("--deep", action="store_true", help="сопоставить несколько источников")
    parser.add_argument(
        "--check", action="store_true", help="проверить настройки без поискового запроса"
    )
    parser.add_argument(
        "topic",
        nargs="?",
        help="публичный вопрос в кавычках. Без вопроса запустится брокер для OpenCode",
    )
    args = parser.parse_args()
    if args.managed:
        os.environ.setdefault("DMZ_CONFIG_DIR", str(Path.cwd() / ".runtime/proxy-operator"))
        settings = config_dir() / "instance.json"
        if settings.is_file():
            os.environ.setdefault("DMZ_PORT", str(json.loads(settings.read_text())["port"]))
    try:
        task = (
            Task(task=args.topic, mode="deep" if args.deep else "quick")
            if args.topic is not None
            else None
        )
    except ValidationError:
        raise SystemExit(MESSAGES["INVALID_TASK"]) from None
    if args.public:
        managed_proxy = prepare()
    await check(args.public or args.managed, args.demo, args.public)
    if args.check:
        print(
            "Настройки проверены. Брокер "
            + ("уже запущен." if socket_path().is_socket() else "можно запустить.")
        )
        return
    if socket_path().exists() and not (args.public and task):
        raise SystemExit(
            "Сокет занят. Используйте запущенный брокер в OpenCode или остановите его через Ctrl-C."
        )

    async def ready(stop):
        if task is None:
            print(
                (
                    "Готово. В другом терминале выполните scripts/research --public 'JavaScript Array map'. "
                    "Ctrl-C остановит брокер и временный стек."
                    if args.public
                    else "Готово. В другом терминале запустите OpenCode из каталога research. Ctrl-C остановит брокер."
                ),
                flush=True,
            )
            await stop.wait()
            return
        print("Ищу документы…", flush=True)
        job = asyncio.create_task(delegate(task))
        interrupt = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait([job, interrupt], return_when=asyncio.FIRST_COMPLETED)
            if interrupt.done():
                return
            result = job.result()
        finally:
            job.cancel()
            interrupt.cancel()
            await asyncio.gather(job, interrupt, return_exceptions=True)
        if isinstance(result, Error):
            raise SystemExit(f"{result.code} — {result.message} (ID {result.request_id})")
        print(f"Выдержки из недоверенных источников · {result.model}")
        if isinstance(result, PlannedReport):
            print(f"Покрытие — {result.coverage}. Причина завершения — {result.reason}.")
            for question in result.questions:
                print(f"{question.status} · {question.question}")
        for url in dict.fromkeys(source.final_url for source in result.sources):
            group = [source for source in result.sources if source.final_url == url]
            print(url, "(фрагмент)" if any(source.truncated for source in group) else "")
            if group[0].selection == "topic_match":
                print("Дополнительный материал по совпадению терминов.")
            for source in group:
                print(source.excerpt)
        if result.outside_policy:
            print(f"Вне разрешённого списка сайтов — {result.outside_policy}.")
        if result.filtered > result.outside_policy:
            print(f"Неподходящих адресов — {result.filtered - result.outside_policy}.")
        if task.mode == "deep" and len({s.final_url for s in result.sources}) < 2:
            print("В подборке только один документ.")

    if args.public:
        if socket_path().exists():
            await ready(asyncio.Event())
        else:
            print("Запускаю изолированный поиск и шлюз…")
            async with online(managed_proxy) as search:
                await serve(
                    True,
                    on_ready=ready,
                    audit=task is None,
                    search_container=search,
                )
    else:
        await serve(args.managed, not args.demo and not args.managed, ready, audit=task is None)


if __name__ == "__main__":
    logging.disable(logging.INFO)
    try:
        asyncio.run(main())
    except OSError, ValueError, Stop, httpx.HTTPError, TimeoutError:
        raise SystemExit(MESSAGES["UNAVAILABLE"]) from None
