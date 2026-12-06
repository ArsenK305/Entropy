import { appHref } from "./demo-mode";
import { useEffect, useRef } from "react";
import type { AppSnapshot } from "./api";
import { API_CONTRACT_MISMATCH_MESSAGE } from "./api-contract";
import { CopyableCommand } from "./WorkspaceWidgets";

export type HelpTopic = "guide" | "connection" | "local-agent";

interface WorkspaceHelpDialogProps {
  topic: HelpTopic;
  loadError: string | null;
  snapshot: AppSnapshot | null;
  live: boolean;
  refreshing: boolean;
  onClose: () => void;
  onRefresh: () => void;
  onOpenMemory: () => void;
  onOpenCareer: () => void;
  onOpenTasks: () => void;
  onOpenLocalAgent: () => void;
}

export function WorkspaceHelpDialog({
  topic,
  loadError,
  snapshot,
  live,
  refreshing,
  onClose,
  onRefresh,
  onOpenMemory,
  onOpenCareer,
  onOpenTasks,
  onOpenLocalAgent,
}: WorkspaceHelpDialogProps) {
  const dialogRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const getFocusableElements = () => Array.from(
      dialog.querySelectorAll<HTMLElement>("button:not([disabled]), a[href], input:not([disabled]), [tabindex]:not([tabindex='-1'])"),
    );
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab") return;

      const focusable = getFocusableElements();
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;
      if (!dialog.contains(document.activeElement)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const openConnectionHelp = topic === "connection";
  const openLocalAgentHelp = topic === "local-agent";

  return (
    <div
      className="workspace-help-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="workspace-help"
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="workspace-help-title"
        aria-describedby="workspace-help-description"
      >
        <header className="workspace-help-header">
          <div>
            <span className="workspace-help-kicker">
              {openConnectionHelp
                ? "ENTROPY · ПОДКЛЮЧЕНИЯ"
                : openLocalAgentHelp ? "ENTROPY · ЛОКАЛЬНЫЙ АГЕНТ" : "ENTROPY · СПРАВКА"}
            </span>
            <h2 id="workspace-help-title">
              {openConnectionHelp
                ? "Как сейчас работает Entropy"
                : openLocalAgentHelp ? "Агент на этом компьютере" : "Куда двигаемся?"}
            </h2>
          </div>
          <button
            className="workspace-help-close"
            type="button"
            autoFocus
            onClick={onClose}
            aria-label="Закрыть справку"
          >
            ×
          </button>
        </header>

        {openConnectionHelp ? (
          <>
            <p id="workspace-help-description" className="workspace-help-intro">
              Здесь показан выбранный режим и проверенные границы. Настроенный адрес интеграции ещё не доказывает, что удалённый сервис доступен.
            </p>
            <div className="workspace-help-actions">
              <article>
                <span>01</span>
                <div>
                  <b>Локальный backend</b>
                  <small>
                    {loadError
                      ? snapshot
                        ? "Последнее обновление не удалось; показан предыдущий снимок состояния."
                        : "Последний запрос не удался. Состояние backend неизвестно."
                      : snapshot
                        ? "Состояние рабочего пространства успешно получено от backend."
                        : "Состояние backend ещё загружается."}
                  </small>
                  <button type="button" disabled={refreshing} aria-busy={refreshing} onClick={onRefresh}>
                    {refreshing ? "Обновляю состояние…" : "Запросить состояние backend →"}
                  </button>
                </div>
              </article>
              <article>
                <span>02</span>
                <div>
                  <b>
                    {!snapshot ? "Режим не проверен" : live ? "Live · модель через API" : "Demo · синтетические ответы"}
                  </b>
                  <small>
                    {loadError
                      ? snapshot
                        ? "Это режим из последнего снимка; backend не удалось обновить."
                        : "После восстановления backend режим появится здесь."
                      : live
                        ? `${snapshot?.model || "Модель OpenAI"} выбрана. Доступ проверяется при отправке сообщения; такой запрос может расходовать API usage.`
                        : snapshot
                          ? "Внешняя модель не вызывается. В этом режиме сообщения не проверяют ключ OpenAI."
                          : "Жду первый ответ backend."}
                  </small>
                </div>
              </article>
              <article>
                <span>03</span>
                <div>
                  <b>Карьерный RAG и контекст</b>
                  <small>
                    Состояние URL и токена видно в разделе «Память». Реальная связь с n8n и Qdrant проверяется отдельным поисковым запросом.
                  </small>
                  <button type="button" onClick={onOpenMemory}>Открыть память и данные →</button>
                </div>
              </article>
              <article>
                <span>04</span>
                <div>
                  <b>Telegram и n8n</b>
                  <small>
                    Argus показывает сохранённые события. Один заказ может дать несколько событий обработки; отсутствие событий само по себе не проверяет доступность webhook.
                  </small>
                  <a href={appHref("/argus")}>Открыть Argus →</a>
                </div>
              </article>
              {loadError === API_CONTRACT_MISMATCH_MESSAGE && (
                <article className="workspace-help-recovery" role="alert">
                  <span>!</span>
                  <div>
                    <b>Backend запущен из старой версии проекта</b>
                    <small>
                      Страница отвечает с API другого контракта. Перезагрузка вкладки это не исправит: нужно перезапустить процесс backend.
                    </small>
                    <small>
                      В окне PowerShell или PyCharm, где запущен Entropy, нажми Ctrl+C. Затем из корня проекта запусти:
                    </small>
                    <CopyableCommand label="команду запуска backend" command=".\.venv\Scripts\python.exe -u app.py" />
                    <small>
                      Если не знаешь, какое окно принадлежит процессу, сначала выполни эту read-only проверку из корня проекта:
                    </small>
                    <CopyableCommand
                      label="команду проверки локальных служб"
                      command="powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\inspect_local_services.ps1"
                    />
                  </div>
                </article>
              )}
            </div>
            <footer className="workspace-help-footer">
              <span>Проверяй секреты в локальной конфигурации.</span>
              <b>Ключи и токены Entropy здесь не показывает.</b>
            </footer>
          </>
        ) : openLocalAgentHelp ? (
          <>
            <p id="workspace-help-description" className="workspace-help-intro">
              Да: отдельный локальный агент может менять файлы Entropy на этом компьютере. Он работает в PowerShell через Ollama и сначала показывает diff; файл меняется только после твоего `/apply ID`.
            </p>
            <div className="workspace-help-actions">
              <article>
                <span>01</span>
                <div>
                  <b>Проверь настройки</b>
                  <small>Открой PowerShell в корне проекта. Проверка не подключается к Telegram и не выводит секреты.</small>
                  <CopyableCommand label="команду проверки агента" command=".\scripts\run_workspace_agent.ps1 -CheckConfig" />
                  <small>Для проверки установленной локальной модели:</small>
                  <CopyableCommand label="команду проверки Ollama" command=".\scripts\run_workspace_agent.ps1 -CheckModel" />
                </div>
              </article>
              <article>
                <span>02</span>
                <div>
                  <b>Запусти консольный режим</b>
                  <small>Сначала запусти Ollama. Агент не требует Telegram и не открывает сетевой порт.</small>
                  <CopyableCommand label="команду запуска локального агента" command=".\scripts\run_workspace_agent.ps1 -Local" />
                </div>
              </article>
              <article>
                <span>03</span>
                <div>
                  <b>Попроси изменить файл и проверь результат</b>
                  <small>В консоли введи `/task`, опиши задачу и закончи отдельной строкой `.`. Посмотри `/diff`; для записи введи `/apply ID`, а чтобы отказаться — `/discard`.</small>
                </div>
              </article>
              <article>
                <span>04</span>
                <div>
                  <b>Границы доступа</b>
                  <small>Один текстовый файл внутри Entropy за запрос. Агент не запускает команды и тесты, не меняет настройки, не удаляет файлы и не делает Git-операции.</small>
                </div>
              </article>
              <article>
                <span>05</span>
                <div>
                  <b>Telegram подключается отдельно</b>
                  <small>Нужны новый приватный бот и твой chat ID в локальном `.env`. Не используй публичный EntropyShop: агент работает на ПК, пока компьютер включён и отдельный процесс запущен.</small>
                </div>
              </article>
            </div>
            <footer className="workspace-help-footer">
              <span>После применения правки проверь её в IDE и запусти подходящие тесты.</span>
              <b>Модель предлагает diff; запись остаётся под твоим контролем.</b>
            </footer>
          </>
        ) : (
          <>
            <p id="workspace-help-description" className="workspace-help-intro">
              Выбери раздел — подскажу следующий понятный шаг.
            </p>
            <div className="workspace-help-actions">
              <article>
                <span>01</span>
                <div>
                  <b>Разобрать вакансию</b>
                  <small>Сверить требования с профилем и получить черновик отклика.</small>
                  <button type="button" onClick={onOpenCareer}>Открыть поиск работы →</button>
                </div>
              </article>
              <article>
                <span>02</span>
                <div>
                  <b>Продолжить работу над проектом</b>
                  <small>Посмотреть план и результат последней задачи Veltrics.</small>
                  <button type="button" onClick={onOpenTasks}>Открыть задачи →</button>
                </div>
              </article>
              <article>
                <span>03</span>
                <div>
                  <b>Посмотреть события</b>
                  <small>Argus показывает локальные события и ответы подключённого workflow.</small>
                  <a href={appHref("/argus")}>Открыть Argus →</a>
                </div>
              </article>
              <article>
                <span>04</span>
                <div>
                  <b>Локальный агент-разработчик</b>
                  <small>Показывает diff и меняет один файл проекта только после твоего подтверждения.</small>
                  <button type="button" onClick={onOpenLocalAgent}>Как запустить на компьютере →</button>
                </div>
              </article>
            </div>
            <footer className="workspace-help-footer">
              <span>Карьерный черновик можно проверить и отредактировать.</span>
              <b>Entropy не отправляет отклик за тебя.</b>
            </footer>
          </>
        )}
      </section>
    </div>
  );
}
