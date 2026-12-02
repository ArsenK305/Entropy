"""Interactive local-console adapter for the bounded workspace agent."""

from __future__ import annotations

from collections.abc import Callable

from entropy_app.dotenv import load_env_file
from entropy_app.workspace_agent import WorkspaceAgent
from entropy_app.workspace_agent_errors import WorkspaceAgentError
from entropy_app.workspace_agent_runtime import (
    ROOT,
    build_workspace_agent,
    check_local_ollama_model,
    local_model_target,
)

LOCAL_SESSION_ID = 0
InputFunction = Callable[[str], str]
OutputFunction = Callable[[str], None]
LOCAL_HELP_TEXT = (
    "Команды локального Workspace Agent:\n"
    "/task <задача> — выбрать один файл и подготовить diff; без текста команда "
    "откроет многострочный ввод до строки `.`\n"
    "/edit — спросить путь к существующему файлу и подготовить diff\n"
    "/create — спросить путь к новому файлу и подготовить diff\n"
    "/files — список доступных текстовых файлов\n"
    "/status — проверить локальный агент и ожидающую правку\n"
    "/history — последние предложения и итоги без текста запросов или diff\n"
    "/diff — показать предложенные изменения\n"
    "/apply ID — применить показанный diff\n"
    "/discard — отбросить diff без записи\n"
    "/exit — завершить консоль (сначала реши судьбу ожидающего diff)\n\n"
    "Файлы и модель обрабатываются на этом ПК. Агент не запускает shell, тесты "
    "или Git-команды."
)


def _read_multiline(
    input_fn: InputFunction, output_fn: OutputFunction, *, label: str
) -> str | None:
    output_fn(f"{label} (введи текст; строка с одной точкой завершает ввод):")
    lines: list[str] = []
    while True:
        try:
            line = input_fn("... ")
        except EOFError:
            return None
        if line == ".":
            return "\n".join(lines).strip()
        lines.append(line)


def _prepare_message(
    line: str,
    input_fn: InputFunction,
    output_fn: OutputFunction,
) -> str | None:
    command, separator, argument = line.partition(" ")
    command = command.casefold()
    if command == "/task" and (not separator or not argument.strip()):
        task = _read_multiline(input_fn, output_fn, label="Опиши задачу")
        return f"/task {task}" if task else None
    if command in {"/edit", "/create"}:
        if "\n" in argument:
            return line
        path = argument.strip()
        if not path:
            try:
                path = input_fn("Путь к файлу: ").strip()
            except EOFError:
                return None
        if not path:
            output_fn("Путь не указан.")
            return None
        description = _read_multiline(
            input_fn,
            output_fn,
            label="Опиши правку" if command == "/edit" else "Опиши новый файл",
        )
        if not description:
            return None
        return f"{command}\n{path}\n{description}"
    return line


def run_local_console(
    agent: WorkspaceAgent,
    *,
    input_fn: InputFunction | None = None,
    output_fn: OutputFunction | None = None,
) -> int:
    """Serve local commands while keeping the agent's explicit apply gate."""
    read = input_fn or input
    write = output_fn or print
    write("Entropy Workspace Agent — локальный режим, без Telegram и shell.")
    write(LOCAL_HELP_TEXT)
    while True:
        try:
            line = read("entropy> ").strip()
        except EOFError:
            pending_id = agent.pending_proposal_id(LOCAL_SESSION_ID)
            if pending_id:
                write(
                    f"Сеанс закрывается с ожидающей правкой {pending_id}. "
                    "Она не применена и будет потеряна; файл не менялся."
                )
            return 0
        except KeyboardInterrupt:
            write("\nОстановка локальной консоли.")
            pending_id = agent.pending_proposal_id(LOCAL_SESSION_ID)
            if pending_id:
                write(
                    f"Ожидающая правка {pending_id} не применена и будет потеряна. "
                    "Файл не менялся."
                )
            return 130

        if not line:
            continue
        command = line.split(maxsplit=1)[0].casefold()
        if command in {"/help", "/start"}:
            write(LOCAL_HELP_TEXT)
            continue
        if command in {"/exit", "/quit"}:
            pending_id = agent.pending_proposal_id(LOCAL_SESSION_ID)
            if pending_id:
                write(
                    f"Сначала примени правку через /diff, затем /apply {pending_id}, "
                    "или отбрось её командой /discard."
                )
                continue
            write("Локальная консоль остановлена.")
            return 0

        try:
            message = _prepare_message(line, read, write)
        except KeyboardInterrupt:
            write("\nВвод команды прерван.")
            pending_id = agent.pending_proposal_id(LOCAL_SESSION_ID)
            if pending_id:
                write(
                    f"Ожидающая правка {pending_id} не применена и будет потеряна. "
                    "Файл не менялся."
                )
            return 130
        if message is None:
            continue
        if message.split(maxsplit=1)[0].casefold() in {"/task", "/edit", "/create"}:
            write("Запрашиваю локальную модель; файл пока не изменяется.")
        try:
            reply = agent.handle_message(
                LOCAL_SESSION_ID, LOCAL_SESSION_ID, message
            )
        except WorkspaceAgentError as exc:
            reply = f"Команда не выполнена: {exc}"
        except KeyboardInterrupt:
            if command == "/apply":
                reply = (
                    "Прерывание во время /apply. Файл мог уже измениться; "
                    "проверь его и локальный журнал перед повтором."
                )
            else:
                reply = (
                    "Команда прервана. Проверь /status и /diff; запись файла "
                    "происходит только по отдельной команде /apply ID."
                )
        write(reply)


def main() -> int:
    """Check loopback Ollama and start the local, interactive adapter."""
    load_env_file(ROOT / ".env")
    base_url, model = local_model_target()
    try:
        installed, models = check_local_ollama_model(base_url, model)
    except (WorkspaceAgentError, ValueError) as exc:
        print(f"Не удалось проверить Ollama: {exc}")
        return 1
    if not installed:
        available = ", ".join(models[:15]) or "не найдены"
        print(
            f"Модель {model} не установлена в локальной Ollama. "
            f"Установленные модели: {available}."
        )
        return 1
    try:
        agent = build_workspace_agent(
            frozenset({LOCAL_SESSION_ID}), workspace_root=ROOT
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Некорректная конфигурация агента: {exc}")
        return 1
    print(f"PASS: Ollama доступна; локальная модель {model} установлена.")
    return run_local_console(agent)


if __name__ == "__main__":
    raise SystemExit(main())
