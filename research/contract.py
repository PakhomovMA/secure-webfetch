"""Public MCP and private operator socket contract."""

import os
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, field_validator, model_validator

from dmz.contract import SECURITY_NOTE, Code, SecurityNote, Strict, URLText
from dmz.local import config_dir
from dmz.policy import canonical

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def socket_path():
    return config_dir() / (
        "online.sock" if os.getenv("DMZ_RESEARCH_LIVE") == "1" else "research.sock"
    )


class Task(Strict):
    task: str = Field(
        min_length=1,
        max_length=240,
        description="One public question or topic, no files, credentials or URLs",
    )
    mode: Literal["quick", "deep"] = "quick"

    @field_validator("task")
    @classmethod
    def public_terms(cls, value):
        # Preserve technical names and versions. Do not send query operators,
        # paths, code delimiters or punctuation from natural language.
        if any(c.isspace() and c != " " for c in value):
            raise ValueError("one line only")
        terms = re.sub(r"""[,?()«»“”"’'—–]+""", " ", value).strip().rstrip(".").split()
        if (
            not 1 <= len(terms) <= 32
            or any(not re.fullmatch(r"\.?[^\W_][\w.-]{0,31}(?:\+\+|#)?", s) for s in terms)
            or re.search(
                r"(?i)\bbearer\s+|\b(?:sk[-_]|gh[pousr]_|github_pat_|AKIA\w{12})|\d{10}", value
            )
            or any(re.fullmatch(r"[a-zA-Z0-9_]{20,}", s) and re.search(r"\d", s) for s in terms)
        ):
            raise ValueError("invalid public topic")
        return " ".join(terms)


class Source(Strict):
    selection: Literal["model", "topic_match"] = "model"
    url: URLText
    final_url: URLText
    redirects: tuple[URLText, ...] = Field(max_length=3)
    document_sha256: Digest
    excerpt: str = Field(min_length=1, max_length=600)
    truncated: bool
    fetch_id: UUID

    @field_validator("url", "final_url")
    @classmethod
    def https(cls, value):
        return str(canonical(value))


class Report(Strict):
    status: Literal["ok"] = "ok"
    request_id: UUID
    trust_level: Literal["untrusted_external_content"]
    security_note: SecurityNote = SECURITY_NOTE
    policy_version: Digest
    sources: tuple[Source, ...] = Field(min_length=1, max_length=4)
    searches: int = Field(ge=1, le=2)
    fetches: int = Field(ge=1, le=4)
    model_calls: int = Field(ge=3, le=7)
    tokens: int = Field(ge=1, le=32000)
    filtered: int = Field(ge=0, le=40)
    outside_policy: int = Field(ge=0, le=40)
    profile: Literal["offline-scripted", "fixture-native", "public-native"]
    model: str = Field(min_length=1, max_length=200)


class Coverage(Strict):
    question: str = Field(min_length=1, max_length=240)
    status: Literal["covered", "gap", "conflict"]
    sources: tuple[Annotated[int, Field(ge=0, lt=4)], ...] = Field(max_length=4)


class PlannedReport(Report):
    # A local budget stop can follow the first search and read.
    model_calls: int = Field(ge=2, le=7)
    coverage: Literal["sufficient", "partial"]
    reason: Literal["covered", "no_progress", "exhausted", "budget", "conflict"]
    questions: tuple[Coverage, ...] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def check_coverage(self):
        complete = all(q.status == "covered" for q in self.questions)
        if complete != (self.coverage == "sufficient") or complete != (self.reason == "covered"):
            raise ValueError("inconsistent coverage")
        if (self.reason == "conflict") != any(q.status == "conflict" for q in self.questions):
            raise ValueError("inconsistent conflict")
        if not any(q.sources for q in self.questions):
            raise ValueError("missing evidence")
        for q in self.questions:
            if len(set(q.sources)) != len(q.sources) or any(
                i >= len(self.sources) for i in q.sources
            ):
                raise ValueError("invalid source reference")
            if q.status == "covered" and not q.sources:
                raise ValueError("missing evidence")
            if (
                q.status == "conflict"
                and len({self.sources[i].document_sha256 for i in q.sources}) < 2
            ):
                raise ValueError("conflict requires separate evidence")
        return self


class Error(Strict):
    status: Literal["error"] = "error"
    request_id: UUID
    code: (
        Code
        | Literal[
            "INVALID_TASK",
            "NO_EVIDENCE",
            "INVALID_STEP",
            "LIMIT",
            "UNAVAILABLE",
            "BROKER_OFFLINE",
            "SEARCH_UNAVAILABLE",
            "MODEL_UNAVAILABLE",
            "MODEL_CONFIG",
            "NO_APPROVED_RESULTS",
        ]
    )
    message: str = Field(max_length=300)

    @classmethod
    def create(cls, request_id, code):
        return cls(request_id=request_id, code=code, message=MESSAGES[code])

    @model_validator(mode="after")
    def fixed(self):
        if self.message != MESSAGES[self.code]:
            raise ValueError("invalid diagnostic")
        return self


MESSAGES = {
    "INVALID_TASK": "Введите публичный вопрос одной строкой до 240 знаков и 32 слов. Уберите секреты, код и пути. Для URL используйте dmz_secure_fetch.",
    "BROKER_OFFLINE": "Нет соединения с брокером. Запустите scripts/research --public для интернета или scripts/research для тестового индекса.",
    "NO_APPROVED_RESULTS": "Поиск нашёл страницы вне разрешённых сайтов. Уточните тему с названием нужного сайта или запросите пересмотр списка у оператора.",
    "NO_EVIDENCE": "Нет доступных фрагментов. Попробуйте более короткую тему. В офлайн-режиме доступен только тестовый индекс.",
    "INVALID_STEP": "Модель нарушила формат шага или повторила запрос. Попробуйте короткую тему в режиме quick.",
    "LIMIT": "Исчерпан бюджет задачи. Сузьте вопрос до одного аспекта.",
    "SEARCH_UNAVAILABLE": "SearXNG не ответил корректно. Проверьте доступ к сервису и разрешён ли формат JSON.",
    "MODEL_CONFIG": "Проверьте .runtime/zeroclaw/config.toml и make provider. Нужен активный agents.research с поддержкой инструментов и max_tokens от 1 до 1024.",
    "MODEL_UNAVAILABLE": "Модель не ответила корректно. Проверьте доступность модели и поддержку вызова инструментов.",
    "UNAVAILABLE": "Один из компонентов недоступен. Запустите scripts/research --check и сверьте ID запроса в журнале.",
    "INVALID_URL": "Некорректный адрес документа. Допускаются публичные HTTPS-страницы.",
    "DENIED_HOST": "Сайт вне разрешённого списка. Оператор может проверить список командой scripts/research --check.",
    "DENIED_IP": "Сетевой адрес запрещён. Передайте ID оператору для проверки DNS и маршрута.",
    "DENIED_REDIRECT": "Переход с исходной страницы запрещён. Чтение остановлено. Передайте ID оператору для проверки перенаправления.",
    "UNSUPPORTED_MIME": "Страница не содержит поддерживаемого текста UTF-8. Выберите текстовую документацию.",
    "TOO_LARGE": "Документ слишком большой или сложный. Выберите отдельный раздел документации.",
    "TIMEOUT": "Время ожидания истекло. Попробуйте quick с более узкой темой.",
    "FETCH_ERROR": "Не удалось получить или разобрать страницу. Проверьте доступность сайта и TLS.",
    "POLICY_UNAVAILABLE": "Не удалось подтвердить текущую политику. Проверьте профиль и готовность DMZ через scripts/research --check.",
    "BUSY": "Сервис занят. Повторите запрос после завершения текущих задач.",
}


Result = TypeAdapter(Report | Error)
PlannedResult = TypeAdapter(PlannedReport | Report | Error)


def plan_enabled():
    return os.getenv("DMZ_RESEARCH_PLAN") == "1"


def result_adapter():
    return PlannedResult if plan_enabled() else Result
