"""Agent interface and safe local demo implementation.

This provider is deliberately deterministic. It demonstrates the handoff flow
without claiming that a language model or coding tool performed the work.
"""


SUPPORTED_REASONING_EFFORTS = frozenset({
    "none", "minimal", "low", "medium", "high", "xhigh", "max",
})


class DemoAgentProvider:
    mode = "local-demo"

    def __init__(
        self,
        entropy_output_tokens: int = 1_200,
        veltrics_output_tokens: int = 800,
        psyche_output_tokens: int = 600,
    ):
        self.entropy_output_tokens = entropy_output_tokens
        self.veltrics_output_tokens = veltrics_output_tokens
        self.psyche_output_tokens = psyche_output_tokens

    def answer_with_references(
        self,
        question: str,
        references: list[dict[str, str]],
        output_token_limit: int | None = None,
    ) -> str:
        """Return retrieved mock excerpts without pretending demo content is live policy."""
        del question, output_token_limit
        excerpts = [f"{item['title']}\n{item['content'][:650]}" for item in references[:3]]
        return (
            "В демо-режиме нашёл эти карточки каталога. Сведения и условия пока демонстрационные:\n\n"
            + "\n\n".join(excerpts)
        )

    def route_message(
        self,
        request_text: str,
        project_context: str = "",
        conversation_context: list[dict] | None = None,
        workspace: str = "general",
        output_token_limit: int | None = None,
        retrieved_reference_context: str = "",
    ) -> dict:
        del project_context, conversation_context, output_token_limit, retrieved_reference_context
        if workspace == "career":
            return {
                "reply": "Модуль поиска работы работает только с подключённой моделью. Включи live-режим, чтобы получить разбор вакансии.",
                "delegate_to_veltrics": False,
            }
        lowered = request_text.lower()
        technical_markers = ("код", "реализ", "исправ", "разработ", "файл", "рефактор", "implement", "bug", "refactor", "veltrics")
        delegate = any(marker in lowered for marker in technical_markers)
        if delegate:
            return {
                "reply": "Понял. Оформляю техническую подзадачу для Veltrics; детали и его предложение будут отдельно в карточке.",
                "delegate_to_veltrics": True,
                "summary": "Техническая подзадача для Veltrics",
                "goal": request_text,
                "steps": ["Уточнить проверяемый результат", "Подготовить ограниченное решение", "Вернуть результат Kars"],
                "developer_task": request_text,
            }
        return {
            "reply": "Я Entropy. В демо-режиме могу поддержать диалог, но ответы пока синтетические. Для реальной работы модели включи live-режим.",
            "delegate_to_veltrics": False,
        }

    def make_plan(self, request_text: str, project_context: str = "", conversation_context: list[dict] | None = None) -> dict[str, str | list[str]]:
        cleaned = " ".join(request_text.split())
        return {
            "summary": (
                "Я понял запрос. В демо-режиме оформил его как задачу и передал Veltrics. "
                "План: уточнить ожидаемый результат, определить минимальный безопасный объём, "
                "подготовить результат и вернуть его тебе на проверку."
            ),
            "goal": cleaned,
            "steps": [
                "Определить проверяемый результат",
                "Выполнить ограниченную подзадачу",
                "Показать итог и следующий шаг Kars",
            ],
        }

    def do_developer_task(self, request_text: str, plan: dict, project_context: str = "", conversation_context: list[dict] | None = None, output_token_limit: int | None = None) -> str:
        return (
            "Это демонстрационный handoff: отдельная модель Veltrics пока не запускалась "
            "и файлы проекта этим шагом не менялись.\n\n"
            f"**Запрос:** {request_text.strip()}\n\n"
            "**Подзадача Veltrics:** подготовить реализацию после согласования требований. "
            "Когда подключим настоящую модель и инструменты, здесь появятся реальные изменения "
            "и ссылки на затронутые файлы."
        )

    def review_developer_task(
        self,
        request_text: str,
        plan: dict,
        developer_result: str,
        project_context: str = "",
        output_token_limit: int | None = None,
    ) -> dict:
        """Return an explicitly synthetic review without claiming model work."""
        return {
            "verdict": "demo_review",
            "summary": (
                "Синтетическая проверка: модель не вызывалась, исходный код не открывался, "
                "файлы проекта не изменялись."
            ),
            "findings": [
                {
                    "severity": "info",
                    "issue": "В демо-режиме Psyche не выполняет независимый модельный анализ.",
                    "recommendation": "Считай вывод предварительным; live-review включается через ENTROPY_MODE=live.",
                }
            ],
        }


def build_agent_provider():
    """Use the live provider only when the user explicitly enables it."""
    import os

    mode = os.environ.get("ENTROPY_MODE", "demo").strip().lower()
    if mode not in {"demo", "live"}:
        raise RuntimeError("ENTROPY_MODE must be either 'demo' or 'live'.")
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    entropy_output_tokens = _configured_output_limit("ENTROPY_MAX_OUTPUT_TOKENS", 1_200)
    veltrics_output_tokens = _configured_output_limit("VELTRICS_MAX_OUTPUT_TOKENS", 800)
    psyche_output_tokens = _configured_output_limit("PSYCHE_MAX_OUTPUT_TOKENS", 600)
    if mode == "demo":
        return DemoAgentProvider(entropy_output_tokens, veltrics_output_tokens, psyche_output_tokens)
    if not api_key or api_key.casefold() == "disabled":
        raise RuntimeError(
            "ENTROPY_MODE is live, but OPENAI_API_KEY is missing or disabled. "
            "Add the key to the local .env file, or set ENTROPY_MODE=demo."
        )

    from entropy_app.openai_provider import OpenAIResponsesProvider

    entropy_model = os.environ.get("ENTROPY_MODEL", "gpt-6.1-sol").strip()
    reasoning_effort = _configured_reasoning_effort("ENTROPY_REASONING_EFFORT", "low")
    return OpenAIResponsesProvider(
        api_key=api_key,
        model=entropy_model,
        veltrics_model=os.environ.get("VELTRICS_MODEL", entropy_model).strip(),
        reasoning_effort=reasoning_effort,
        entropy_output_tokens=entropy_output_tokens,
        veltrics_output_tokens=veltrics_output_tokens,
        psyche_output_tokens=psyche_output_tokens,
    )


def _configured_reasoning_effort(name: str, default: str) -> str:
    """Normalize a known Responses API effort; model-specific support stays with the API."""
    import os

    value = os.environ.get(name, default).strip().lower()
    if value not in SUPPORTED_REASONING_EFFORTS:
        choices = ", ".join(sorted(SUPPORTED_REASONING_EFFORTS))
        raise RuntimeError(f"{name} must be one of: {choices}.")
    return value


def _configured_output_limit(name: str, default: int) -> int:
    """Read a hard per-call output cap from the environment."""
    import os

    raw_value = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer between 16 and 100000.") from exc
    if not 16 <= value <= 100_000:
        raise RuntimeError(f"{name} must be an integer between 16 and 100000.")
    return value
