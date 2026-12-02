import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import { api, type CareerApplication } from "./api";
import {
  decodeCareerApplicationsCsvBytes,
  findCareerCsvDuplicates,
  getCareerImportPayloadSizeError,
  MAX_CAREER_CSV_BYTES,
  parseCareerApplicationsCsv,
  type CareerCsvPreview,
} from "./career-application-csv";
import { careerApplicationStatusMeta } from "./career-application-presentation";
import { russianCountForm } from "./text-formatting";

interface CareerApplicationsImportProps {
  loading: boolean;
  loadError: string | null;
  loadAllForComparison: () => Promise<CareerApplication[]>;
  onImportStarted: () => void;
  onImported: (count: number) => void;
}

export function CareerApplicationsImport({
  loading,
  loadError,
  loadAllForComparison,
  onImportStarted,
  onImported,
}: CareerApplicationsImportProps) {
  const [preview, setPreview] = useState<CareerCsvPreview | null>(null);
  const [fileName, setFileName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [comparisonError, setComparisonError] = useState<string | null>(null);
  const [comparisonApplications, setComparisonApplications] = useState<CareerApplication[] | null>(null);
  const [duplicatesAcknowledged, setDuplicatesAcknowledged] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const fileReadSequence = useRef(0);

  const duplicates = useMemo(
    () => preview
      ? findCareerCsvDuplicates(preview.rows, comparisonApplications || [])
      : { alreadyInTracker: [], repeatedInFile: [] },
    [preview, comparisonApplications],
  );
  const duplicateRowNumbers = useMemo(
    () => new Set([...duplicates.alreadyInTracker, ...duplicates.repeatedInFile]),
    [duplicates],
  );
  const hasDuplicates = duplicateRowNumbers.size > 0;

  const checkDuplicates = async (
    nextPreview: CareerCsvPreview,
    requestSequence = fileReadSequence.current,
  ) => {
    if (!nextPreview.rows.length || nextPreview.errors.length) return;
    setChecking(true);
    setComparisonError(null);
    setComparisonApplications(null);
    try {
      const applications = await loadAllForComparison();
      if (fileReadSequence.current === requestSequence) {
        setComparisonApplications(applications);
      }
    } catch (comparisonFailure) {
      if (fileReadSequence.current === requestSequence) {
        setComparisonError(comparisonFailure instanceof Error ? comparisonFailure.message : "Не удалось проверить весь трекер.");
      }
    } finally {
      if (fileReadSequence.current === requestSequence) setChecking(false);
    }
  };

  const chooseFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    const requestSequence = ++fileReadSequence.current;
    onImportStarted();
    setFileName(file.name);
    setError(null);
    setDuplicatesAcknowledged(false);
    setComparisonApplications(null);
    setComparisonError(null);
    setPreview(null);
    if (file.size > MAX_CAREER_CSV_BYTES) {
      setPreview({ rows: [], errors: [] });
      setError("CSV больше 1 МБ. Раздели его на файлы поменьше.");
      return;
    }
    try {
      const csvBytes = await file.arrayBuffer();
      if (fileReadSequence.current !== requestSequence) return;
      const nextPreview = parseCareerApplicationsCsv(decodeCareerApplicationsCsvBytes(csvBytes));
      setPreview(nextPreview);
      if (!nextPreview.errors.length && nextPreview.rows.length) {
        const payloadSizeError = getCareerImportPayloadSizeError(nextPreview.rows);
        if (payloadSizeError) setError(payloadSizeError);
        else await checkDuplicates(nextPreview, requestSequence);
      }
    } catch (readFailure) {
      if (fileReadSequence.current !== requestSequence) return;
      setPreview({ rows: [], errors: [] });
      setError(readFailure instanceof Error ? readFailure.message : "Не удалось прочитать CSV.");
    }
  };

  const close = () => {
    if (saving) return;
    fileReadSequence.current += 1;
    setPreview(null);
    setError(null);
    setDuplicatesAcknowledged(false);
    setComparisonError(null);
    setComparisonApplications(null);
  };

  const importRows = async () => {
    if (!preview?.rows.length || preview.errors.length || saving || checking || !comparisonApplications || comparisonError || (hasDuplicates && !duplicatesAcknowledged)) return;
    const payloadSizeError = getCareerImportPayloadSizeError(preview.rows);
    if (payloadSizeError) {
      setError(payloadSizeError);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const result = await api.importCareerApplications(preview.rows);
      onImported(result.imported_count);
      setPreview(null);
    } catch (importFailure) {
      setError(importFailure instanceof Error ? importFailure.message : "Не удалось импортировать CSV.");
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    const currentDialog = dialog.current;
    if (!currentDialog) return;
    if (preview && !currentDialog.open) currentDialog.showModal();
    else if (!preview && currentDialog.open) currentDialog.close();
  }, [preview]);

  return (
    <>
      <input
        ref={input}
        className="career-import-input"
        type="file"
        accept=".csv"
        aria-label="Выбрать CSV-файл вакансий"
        onChange={(event) => void chooseFile(event)}
      />
      <button
        ref={trigger}
        className="career-secondary-button"
        type="button"
        disabled={loading || Boolean(loadError) || saving}
        aria-busy={loading}
        title={loading ? "Дождись загрузки трекера, чтобы проверить возможные повторы." : loadError ? "Сначала восстанови загрузку списка откликов." : undefined}
        onClick={() => input.current?.click()}
      >
        {loading ? "Загружаю трекер…" : "Импорт CSV"}
      </button>

      <dialog
        className="career-dialog career-import-dialog"
        ref={dialog}
        aria-labelledby="career-import-title"
        onCancel={(event) => { event.preventDefault(); close(); }}
        onClose={() => {
          fileReadSequence.current += 1;
          setChecking(false);
          setPreview(null);
          setDuplicatesAcknowledged(false);
          setComparisonError(null);
          setComparisonApplications(null);
          window.requestAnimationFrame(() => trigger.current?.focus());
        }}
        onClick={(event) => { if (event.target === dialog.current) close(); }}
      >
        <section>
          <header className="career-dialog-header">
            <div>
              <span className="career-tracker-eyebrow">ПЕРЕНОС ДАННЫХ · {fileName}</span>
              <h2 id="career-import-title">Импорт вакансий из CSV</h2>
              <p>Проверь распознанные строки перед сохранением.</p>
            </div>
            <button className="career-dialog-close" type="button" onClick={close} aria-label="Закрыть предпросмотр импорта">×</button>
          </header>
          <div className="career-import-content">
            {error && <p className="career-import-error" role="alert">{error}</p>}
            {checking && <p className="career-import-state" role="status">Сверяю возможные повторы со всем трекером…</p>}
            {comparisonError && (
              <div className="career-import-duplicate-warning" role="alert">
                <span>Не удалось проверить повторы по всем вакансиям: {comparisonError}</span>
                <button className="career-secondary-button" type="button" disabled={checking} onClick={() => preview && void checkDuplicates(preview)}>
                  Проверить ещё раз
                </button>
              </div>
            )}
            {preview?.errors.length ? (
              <div className="career-import-errors" role="alert">
                <b>Импорт не изменит базу: исправь строки в CSV.</b>
                <ul>{preview.errors.slice(0, 8).map((item) => <li key={item}>{item}</li>)}</ul>
                {preview.errors.length > 8 && <small>И ещё ошибок: {preview.errors.length - 8}.</small>}
              </div>
            ) : preview?.rows.length ? (
              <>
                <div className="career-import-count"><b>{preview.rows.length}</b><span>{russianCountForm(preview.rows.length, "вакансия распознана", "вакансии распознаны", "вакансий распознано")}</span></div>
                {hasDuplicates && comparisonApplications && (
                  <div className="career-import-duplicate-warning" role="status">
                    <b>Возможные повторы: {duplicates.alreadyInTracker.length} уже в трекере · {duplicates.repeatedInFile.length} повторяются в файле.</b>
                    <span>Сверяем компанию и должность со всеми вакансиями в базе и строками этого файла. Совпадения не удаляются автоматически.</span>
                    <label>
                      <input
                        type="checkbox"
                        checked={duplicatesAcknowledged}
                        onChange={(event) => setDuplicatesAcknowledged(event.currentTarget.checked)}
                      />
                      <span>Я проверил совпадения и хочу добавить строки отдельными карточками.</span>
                    </label>
                  </div>
                )}
                <ol className="career-import-preview">
                  {preview.rows.slice(0, 6).map((row) => (
                    <li key={row.row_number}>
                      <span>строка {row.row_number}</span>
                      <b>{row.values.job_title}</b>
                      <small>{row.values.company} · {careerApplicationStatusMeta[row.values.status || "saved"].label}</small>
                      {duplicateRowNumbers.has(row.row_number) && <em>возможный повтор</em>}
                    </li>
                  ))}
                </ol>
                {preview.rows.length > 6 && <small className="career-import-more">И ещё {preview.rows.length - 6} строк.</small>}
              </>
            ) : !error ? <p className="career-import-error" role="alert">В файле не найдены строки вакансий.</p> : null}
            <p className="career-import-note">Сохранение произойдёт одной операцией: при ошибке не добавится ни одна строка. Импорт не объединяет дубликаты и ничего не отправляет работодателям.</p>
          </div>
          <footer className="career-dialog-footer">
            <span>Принимается CSV Entropy и таблица с колонками Company / Job Title или Компания / Должность. CSV должен быть в UTF-8.</span>
            <div className="career-import-actions">
              <button className="career-secondary-button" type="button" disabled={saving} onClick={close}>Отмена</button>
              <button className="career-primary-button" type="button" disabled={saving || checking || !comparisonApplications || Boolean(comparisonError) || !preview?.rows.length || Boolean(preview?.errors.length) || Boolean(error) || (hasDuplicates && !duplicatesAcknowledged)} onClick={() => void importRows()}>
                {saving ? "Сохраняю…" : `Добавить ${preview?.rows.length || 0}`}
              </button>
            </div>
          </footer>
        </section>
      </dialog>
    </>
  );
}
