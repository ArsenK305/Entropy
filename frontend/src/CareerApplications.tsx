import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api, type CareerActivityType, type CareerApplication, type CareerApplicationInput, type CareerApplicationStatus, type Conversation } from "./api";
import { CareerApplicationsImport } from "./CareerApplicationsImport";
import { CareerApplicationActionItems } from "./CareerApplicationActionItems";
import { CareerActionItemsOverview } from "./CareerActionItemsOverview";
import { CareerApplicationStageDistribution } from "./CareerApplicationStageDistribution";
import { CareerApplicationMessageDraft } from "./CareerApplicationMessageDraft";
import { CareerApplicationFormContent, type CareerApplicationFormValues } from "./CareerApplicationFormContent";
import { CareerApplicationActivitySection } from "./CareerApplicationActivitySection";
import { CareerApplicationDetailsFields } from "./CareerApplicationDetailsFields";
import CareerApplicationBoard from "./CareerApplicationBoard";
import { careerApplicationRequestErrorMessage, careerEmptyResultsMessage, filterAndSortCareerApplications, hasUnsavedCareerActivityDraft, hasUpcomingFollowUp, hasUnsavedFormChanges, isCareerApplicationClosed, needsFollowUp, toggleCareerFilter, type CareerActivityDiscardAction, type CareerFilter, type CareerSortOrder } from "./career-application-utils";
import { clearPendingCareerActivityRequestId, createCareerActivitySignature, getOrCreatePendingCareerActivityRequestId, restorePendingCareerActivityRequestIds } from "./career-activity-request-id";
import { careerFollowUpCalendarFileName, createCareerFollowUpCalendar } from "./career-calendar";
import {
  careerApplicationStageGuidance,
  careerApplicationStatusMeta,
  careerFollowUpState,
  createCareerFollowUpDraft,
  createCareerMessageDraftSubject,
  formatCareerDate,
} from "./career-application-presentation";
import {
  buildCareerApplicationSourcePrefill,
  careerApplicationActionForStatus,
  careerResumeActionForStatus,
  type CareerApplicationDraftField,
  type CareerApplicationIntent,
} from "./career-application-workflow";
import { safeExternalHttpsHref } from "./external-links";
import { safeContactEmailDraftHref, safeContactEmailHref } from "./contact-email";
import { copyTextToClipboard } from "./clipboard";
import { useCareerApplicationCollection } from "./useCareerApplicationCollection";
import { useCareerApplicationActivity } from "./useCareerApplicationActivity";
import { useCareerApplicationMessageDraft } from "./useCareerApplicationMessageDraft";
import { CareerApplicationToolbar } from "./CareerApplicationToolbar";
import { useLocalDate } from "./useLocalDate";
import { careerApplicationPacketFileName } from "./career-application-packet";
import { loadCareerApplicationPacket } from "./career-application-packet-loader";
import "./career-applications.css";

const statuses = Object.keys(careerApplicationStatusMeta) as CareerApplicationStatus[];

const activeStatuses = statuses.filter((status) => status !== "archived");

const emptyForm = (conversationId: string | null = null): CareerApplicationFormValues => ({
  company: "", job_title: "", job_description: "", source_url: "", contact_name: "", contact_email: "", contact_url: "", location: "", salary_range: "", interest_rating: null, notes: "", status: "saved", conversation_id: conversationId || "", follow_up_date: null,
});

export default function CareerApplications({
  conversations,
  onOpenConversation,
  onAnalyzeApplication,
  applicationDraftRequest,
  onApplicationDraftConsumed,
}: {
  conversations: Conversation[];
  onOpenConversation: (conversationId: string) => void;
  onAnalyzeApplication: (application: CareerApplication, intent: CareerApplicationIntent) => void;
  applicationDraftRequest: {
    requestId: string;
    conversationId: string;
    sourceText: string;
    sourceTextTruncated: boolean;
    existingApplication: CareerApplication | null;
  } | null;
  onApplicationDraftConsumed: (requestId: string) => void;
}) {
  const [actionItemsOverviewRevision, setActionItemsOverviewRevision] = useState(0);
  const today = useLocalDate();
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<CareerFilter>("all");
  const [sortOrder, setSortOrder] = useState<CareerSortOrder>("updated");
  const [viewMode, setViewMode] = useState<"list" | "board">("list");
  const [formOpen, setFormOpen] = useState(false);
  const [discardConfirmationOpen, setDiscardConfirmationOpen] = useState(false);
  const [editing, setEditing] = useState<CareerApplication | null>(null);
  const [values, setValues] = useState<CareerApplicationFormValues>(() => emptyForm());
  const [sourceMessagePrefilled, setSourceMessagePrefilled] = useState(false);
  const [sourceMessageTruncated, setSourceMessageTruncated] = useState(false);
  const [sourceMessageExtractedFields, setSourceMessageExtractedFields] = useState<CareerApplicationDraftField[]>([]);
  const [selected, setSelected] = useState<CareerApplication | null>(null);
  const [statusSaving, setStatusSaving] = useState(false);
  const [activityFormOpen, setActivityFormOpen] = useState(false);
  const [activityType, setActivityType] = useState<CareerActivityType>("contact");
  const [activityNote, setActivityNote] = useState("");
  const [activityDiscardAction, setActivityDiscardAction] = useState<CareerActivityDiscardAction | null>(null);
  const [activitySaving, setActivitySaving] = useState(false);
  const [activitySaveError, setActivitySaveError] = useState<string | null>(null);
  const activityQuery = useCareerApplicationActivity({
    applicationId: selected?.id ?? null,
    updatedAt: selected?.updated_at ?? null,
  });
  const { activity, loading: activityLoading, error: activityError } = activityQuery;
  const pendingActivityRequests = useRef(new Map<string, string>());
  const pendingActivityRequestsRestored = useRef(false);
  const messageDraftController = useCareerApplicationMessageDraft(selected?.id ?? null);
  const {
    draft: messageDraft,
    draftState: messageDraftState,
    hasDraft: hasMessageDraft,
    saveStatus: messageDraftSaveStatus,
    feedback: messageCopyStatus,
    setFeedback: setMessageCopyStatus,
  } = messageDraftController;
  const [calendarExportStatus, setCalendarExportStatus] = useState("");
  const [packetExport, setPacketExport] = useState<{ applicationId: string; message: string; error: boolean } | null>(null);
  const [packetExporting, setPacketExporting] = useState(false);
  const [importSuccess, setImportSuccess] = useState("");
  const [deleteConfirmationOpen, setDeleteConfirmationOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const formDialog = useRef<HTMLDialogElement>(null);
  const detailDialog = useRef<HTMLDialogElement>(null);
  const deleteActionButton = useRef<HTMLButtonElement>(null);
  const deleteCancelButton = useRef<HTMLButtonElement>(null);
  const messageDraftInput = useRef<HTMLTextAreaElement>(null);
  const pendingRecordedFollowUpApplicationId = useRef<string | null>(null);
  const packetExportRequest = useRef(0);
  const activityNoteInput = useRef<HTMLTextAreaElement>(null);
  const activityDiscardStayButton = useRef<HTMLButtonElement>(null);
  const activityFormToggle = useRef<HTMLButtonElement>(null);
  const formTrigger = useRef<HTMLElement | null>(null);
  const formFocusTarget = useRef<string | null>(null);
  const initialFormValues = useRef<CareerApplicationFormValues>(emptyForm());
  const discardReturnFocus = useRef<HTMLElement | null>(null);
  const discardStayButton = useRef<HTMLButtonElement>(null);
  const addApplicationButton = useRef<HTMLButtonElement>(null);
  const consumedDraftRequest = useRef<string | null>(null);
  const detailTrigger = useRef<HTMLElement | null>(null);
  const collection = useCareerApplicationCollection({ search, filter, viewMode, asOfDate: today });
  const {
    applications,
    summary,
    summaryError,
    loading,
    loadError,
    hasMoreApplications,
    loadingMoreApplications,
    loadingAllApplications,
    loadMoreError,
    exportingApplications,
    exportError,
    exportingCalendar,
    calendarCollectionError,
    calendarCollectionStatus,
    boardReloadVersion,
    applicationMatchCount,
    refresh,
    refreshSummary,
    loadAllForImportComparison,
    invalidateApplicationReads,
    refreshAfterMutation,
    loadMoreApplications,
    loadAllApplications,
    exportAllApplications,
    exportAllFollowUpsToCalendar,
  } = collection;

  const updateMessageDraft = messageDraftController.updateDraft;
  const closeMessageDraft = () => { void messageDraftController.removeDraft(); };
  const retryMessageDraftSave = messageDraftController.retrySave;
  const retryMessageDraftLoad = messageDraftController.retryLoad;

  const updateFilter = (next: CareerFilter | ((current: CareerFilter) => CareerFilter)) => {
    collection.invalidateFilterRead();
    setViewMode("list");
    setFilter(next);
  };
  const updateSearch = (next: string) => {
    collection.invalidateFilterRead();
    setSearch(next);
  };

  const finishCareerImport = (count: number) => {
    refreshAfterMutation();
    setImportSuccess(`Добавлено вакансий: ${count}. Записи сохранены локально; отклики не отправлялись.`);
  };

  useEffect(() => {
    const dialog = formDialog.current;
    if (!dialog) return;
    if (formOpen && !dialog.open) {
      dialog.showModal();
      const focusTarget = formFocusTarget.current;
      const target = focusTarget ? dialog.querySelector<HTMLElement>(`#${focusTarget}`) : null;
      (target || dialog.querySelector<HTMLElement>("input"))?.focus();
      formFocusTarget.current = null;
    } else if (!formOpen && dialog.open) dialog.close();
  }, [formOpen]);

  useEffect(() => {
    if (!discardConfirmationOpen) return;
    window.requestAnimationFrame(() => discardStayButton.current?.focus());
  }, [discardConfirmationOpen]);

  useEffect(() => {
    if (!activityDiscardAction) return;
    window.requestAnimationFrame(() => activityDiscardStayButton.current?.focus());
  }, [activityDiscardAction]);

  useEffect(() => {
    if (!deleteConfirmationOpen) return;
    window.requestAnimationFrame(() => deleteCancelButton.current?.focus());
  }, [deleteConfirmationOpen]);

  useEffect(() => {
    const dialog = detailDialog.current;
    if (!dialog) return;
    if (selected && !formOpen && !dialog.open) dialog.showModal();
    else if (!selected && dialog.open) dialog.close();
  }, [selected, formOpen]);

  useEffect(() => {
    packetExportRequest.current += 1;
    setPacketExport(null);
    setPacketExporting(false);
  }, [selected?.id]);

  useEffect(() => {
    if (!selected) {
      setActivityFormOpen(false);
      setActivityNote("");
      setActivityType("contact");
      setActivityDiscardAction(null);
      setActivitySaveError(null);
    }
  }, [selected?.id]);

  useEffect(() => {
    pendingRecordedFollowUpApplicationId.current = null;
  }, [selected?.id]);

  useEffect(() => {
    setCalendarExportStatus("");
  }, [selected?.id, selected?.status, selected?.follow_up_date]);

  const counts = useMemo(() => statuses.reduce((result, status) => {
    result[status] = applications.filter((application) => application.status === status).length;
    return result;
  }, {} as Record<CareerApplicationStatus, number>), [applications]);
  const visibleCounts = summary?.status_counts || counts;
  const followUpCount = summary?.due_follow_up_count ?? applications.filter((application) => needsFollowUp(application, today)).length;
  const upcomingFollowUpCount = summary?.upcoming_follow_up_count ?? applications.filter((application) => hasUpcomingFollowUp(application, today)).length;
  const totalCount = summary?.total_count ?? applications.length;
  const emptyResultsMessage = careerEmptyResultsMessage(filter, search);
  const filtered = useMemo(
    () => filterAndSortCareerApplications(applications, filter, "", sortOrder, today),
    [applications, filter, sortOrder, today],
  );
  const forcedFollowUpSort = filter === "follow_up" || filter === "follow_up_week";
  const sortHint = filter === "follow_up"
    ? "По дате связи: просроченные и ближайшие сначала."
    : filter === "follow_up_week" ? "По дате связи: ближайшие сначала." : null;
  const selectedConversationId = selected?.conversation_id || null;
  const selectedResumeAction = selected
    ? careerResumeActionForStatus(selected.status)
    : null;
  const selectedConversation = selected?.conversation_id
    ? conversations.find((conversation) => conversation.id === selected.conversation_id)
    : null;
  const selectedContactUrl = selected ? safeExternalHttpsHref(selected.contact_url) : null;
  const selectedContactEmailHref = selected ? safeContactEmailHref(selected.contact_email) : null;
  const selectedContactEmailDraftHref = selected && messageDraft.trim()
    ? safeContactEmailDraftHref(
      selected.contact_email,
      createCareerMessageDraftSubject(selected),
      messageDraft.trim(),
    )
    : null;
  const selectedSourceUrl = selected ? safeExternalHttpsHref(selected.source_url) : null;
  const formHasUnsavedChanges = hasUnsavedFormChanges(values, initialFormValues.current);

  const openForm = (
    trigger: HTMLElement,
    application?: CareerApplication,
    linkedConversationId?: string,
    focusTarget?: string,
    sourceDraft?: { text: string; truncated: boolean },
  ) => {
    formTrigger.current = trigger;
    formFocusTarget.current = focusTarget || null;
    setEditing(application || null);
    const sourcePrefill = !application
      ? buildCareerApplicationSourcePrefill(sourceDraft)
      : null;
    const nextValues = application ? {
      company: application.company,
      job_title: application.job_title,
      job_description: application.job_description,
      source_url: application.source_url,
      contact_name: application.contact_name,
      contact_email: application.contact_email,
      contact_url: application.contact_url,
      location: application.location,
      salary_range: application.salary_range,
      interest_rating: application.interest_rating,
      notes: application.notes,
      status: application.status,
      conversation_id: application.conversation_id || "",
      follow_up_date: application.follow_up_date,
    } : {
      ...emptyForm(linkedConversationId || null),
      company: sourcePrefill?.company || "",
      job_title: sourcePrefill?.job_title || "",
      source_url: sourcePrefill?.source_url || "",
      location: sourcePrefill?.location || "",
      salary_range: sourcePrefill?.salary_range || "",
      job_description: sourcePrefill?.job_description || "",
    };
    setSourceMessagePrefilled(sourcePrefill?.source_message_prefilled || false);
    setSourceMessageTruncated(sourcePrefill?.source_message_truncated || false);
    setSourceMessageExtractedFields(sourcePrefill?.extracted_fields || []);
    initialFormValues.current = nextValues;
    discardReturnFocus.current = null;
    setDiscardConfirmationOpen(false);
    setValues(nextValues);
    setSaveError(null);
    setFormOpen(true);
  };

  useEffect(() => {
    const request = applicationDraftRequest;
    if (!request || consumedDraftRequest.current === request.requestId) return;
    const trigger = addApplicationButton.current;
    if (!trigger) return;
    consumedDraftRequest.current = request.requestId;
    if (request.existingApplication) {
      detailTrigger.current = trigger;
      setSelected(request.existingApplication);
      onApplicationDraftConsumed(request.requestId);
      return;
    }
    openForm(trigger, undefined, request.conversationId, undefined, {
      text: request.sourceText,
      truncated: request.sourceTextTruncated,
    });
    onApplicationDraftConsumed(request.requestId);
  }, [applicationDraftRequest, onApplicationDraftConsumed]);

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setDiscardConfirmationOpen(false);
    discardReturnFocus.current = null;
    setSaveError(null);
    const payload: CareerApplicationInput = {
      ...values,
      job_description: values.job_description?.trim() || "",
      source_url: values.source_url?.trim() || "",
      contact_name: values.contact_name?.trim() || "",
      contact_email: values.contact_email?.trim() || "",
      contact_url: values.contact_url?.trim() || "",
      location: values.location?.trim() || "",
      salary_range: values.salary_range?.trim() || "",
      interest_rating: values.interest_rating ?? null,
      notes: values.notes?.trim() || "",
      conversation_id: values.conversation_id || null,
      follow_up_date: values.follow_up_date || null,
    };
    try {
      const result = editing
        ? await api.updateCareerApplication(editing.id, payload)
        : await api.createCareerApplication(payload);
      refreshAfterMutation();
      if (editing) setSelected(result.application);
      if (editing) activityQuery.refresh();
      setDiscardConfirmationOpen(false);
      setFormOpen(false);
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "Не удалось сохранить вакансию.");
    } finally {
      setSaving(false);
    }
  };

  const changeStatus = async (status: CareerApplicationStatus) => {
    if (!selected || statusSaving || selected.status === status) return;
    setStatusSaving(true);
    setSaveError(null);
    try {
      const result = await api.updateCareerApplication(selected.id, { status });
      refreshAfterMutation();
      setSelected(result.application);
      activityQuery.refresh();
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "Не удалось обновить этап.");
    } finally {
      setStatusSaving(false);
    }
  };

  const openDeleteConfirmation = () => {
    if (!selected || deleting || saving || statusSaving || activitySaving || messageDraftSaveStatus === "saving") return;
    setDeleteError(null);
    setDeleteConfirmationOpen(true);
  };

  const cancelDeleteConfirmation = () => {
    if (deleting) return;
    setDeleteConfirmationOpen(false);
    setDeleteError(null);
    window.requestAnimationFrame(() => deleteActionButton.current?.focus());
  };

  const deleteSelectedApplication = async () => {
    if (!selected || deleting || saving || statusSaving || activitySaving || messageDraftSaveStatus === "saving") return;
    const applicationId = selected.id;
    const retryDraftAfterDeleteFailure = messageDraftState?.applicationId === applicationId
      && messageDraftSaveStatus !== "saved";
    messageDraftController.invalidatePendingWrites();
    setDeleting(true);
    setDeleteError(null);
    try {
      const result = await api.deleteCareerApplication(applicationId);
      if (!result.deleted) throw new Error("Отклик не был удалён. Обнови список и попробуй ещё раз.");

      messageDraftController.forgetApplication(applicationId);
      pendingRecordedFollowUpApplicationId.current = null;
      detailTrigger.current = addApplicationButton.current;
      setDeleteConfirmationOpen(false);
      setSelected(null);
      setSaveError(null);
      setActivityFormOpen(false);
      setActivityNote("");
      setActivityType("contact");
      setActivitySaveError(null);
      setActivityDiscardAction(null);
      refreshAfterMutation();
    } catch (error) {
      setDeleteError(careerApplicationRequestErrorMessage(error, "Не удалось удалить отклик."));
      if (retryDraftAfterDeleteFailure) {
        messageDraftController.markDirtyAfterDeleteFailure(applicationId);
      }
    } finally {
      setDeleting(false);
    }
  };

  const saveActivity = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selected || activitySaving) return;
    setActivityDiscardAction(null);
    setActivitySaving(true);
    setActivitySaveError(null);
    const note = activityNote.trim();
    try {
      let storage: Storage | undefined;
      try {
        storage = window.sessionStorage;
      } catch {
        storage = undefined;
      }
      if (!pendingActivityRequestsRestored.current) {
        restorePendingCareerActivityRequestIds(pendingActivityRequests.current, storage);
        pendingActivityRequestsRestored.current = true;
      }
      const signature = await createCareerActivitySignature(selected.id, activityType, note);
      const requestId = getOrCreatePendingCareerActivityRequestId(
        pendingActivityRequests.current,
        signature,
        () => crypto.randomUUID(),
        storage,
      );
      await api.addCareerApplicationActivity(selected.id, {
        activity_type: activityType,
        note,
        request_id: requestId,
      });
      clearPendingCareerActivityRequestId(
        pendingActivityRequests.current,
        signature,
        requestId,
        storage,
      );
      if (pendingRecordedFollowUpApplicationId.current === selected.id) {
        await messageDraftController.removeDraft(
          selected.id,
          "Запись сохранена, но черновик не удалось удалить. Нажми ×, чтобы повторить удаление.",
        );
        pendingRecordedFollowUpApplicationId.current = null;
      }
      setActivityNote("");
      setActivityType("contact");
      setActivityFormOpen(false);
      activityQuery.refresh();
    } catch (error) {
      setActivitySaveError(careerApplicationRequestErrorMessage(error, "Не удалось сохранить запись."));
    } finally {
      setActivitySaving(false);
    }
  };

  const finishCloseDetails = async () => {
    if (activitySaving || statusSaving) return;
    if (messageDraftSaveStatus === "saving") {
      setMessageCopyStatus("Дождись завершения операции с черновиком, затем закрой карточку.");
      return;
    }
    if (selected && messageDraftState?.applicationId === selected.id && messageDraftSaveStatus !== "saved") {
      const saved = await messageDraftController.saveBeforeClose(
        "Не удалось сохранить черновик. Карточка осталась открыта — попробуй ещё раз.",
      );
      if (!saved) return;
    }
    pendingRecordedFollowUpApplicationId.current = null;
    setSelected(null);
    setSaveError(null);
    setActivityFormOpen(false);
    setActivityNote("");
    setActivityType("contact");
    setActivitySaveError(null);
    setActivityDiscardAction(null);
    window.requestAnimationFrame(() => detailTrigger.current?.focus());
  };

  const openManualActivityDraft = (type: CareerActivityType, note: string) => {
    setActivityType(type);
    setActivityNote(note);
    setActivitySaveError(null);
    setActivityDiscardAction(null);
    setActivityFormOpen(true);
    window.requestAnimationFrame(() => activityNoteInput.current?.focus());
  };

  const openFollowUpActivityDraft = () => {
    openManualActivityDraft("follow_up", "Follow-up отправлен вручную.");
  };

  const applyActivityDiscard = (action: CareerActivityDiscardAction) => {
    if (action === "close-details") {
      void finishCloseDetails();
      return;
    }
    if (action === "replace-with-follow-up") {
      openFollowUpActivityDraft();
      return;
    }
    if (action === "replace-with-contact") {
      openManualActivityDraft(
        "contact",
        "Благодарность после собеседования отправлена вручную.",
      );
      return;
    }
    if (action === "replace-with-offer-response") {
      openManualActivityDraft("contact", "Ответ на предложение отправлен вручную.");
      return;
    }
    pendingRecordedFollowUpApplicationId.current = null;
    setActivityNote("");
    setActivitySaveError(null);
    setActivityDiscardAction(null);
    setActivityFormOpen(false);
    window.requestAnimationFrame(() => activityFormToggle.current?.focus());
  };

  const requestActivityDiscard = (action: CareerActivityDiscardAction) => {
    if (activitySaving) return;
    if (action === "close-details" && messageDraftSaveStatus === "saving") {
      setMessageCopyStatus("Дождись завершения операции с черновиком, затем закрой карточку.");
      return;
    }
    if (hasUnsavedCareerActivityDraft(activityType, activityNote)) {
      setActivityDiscardAction(action);
      return;
    }
    applyActivityDiscard(action);
  };

  const toggleActivityForm = () => {
    if (activityFormOpen) {
      requestActivityDiscard("close-form");
      return;
    }
    setActivityFormOpen(true);
    setActivitySaveError(null);
    window.requestAnimationFrame(() => activityNoteInput.current?.focus());
  };

  const continueActivityEditing = () => {
    pendingRecordedFollowUpApplicationId.current = null;
    setActivityDiscardAction(null);
    setActivityFormOpen(true);
    window.requestAnimationFrame(() => activityNoteInput.current?.focus());
  };

  const discardActivityDraft = () => {
    if (activitySaving || !activityDiscardAction || (activityDiscardAction === "close-details" && statusSaving)) return;
    if (activityDiscardAction === "close-details" && messageDraftSaveStatus === "saving") {
      setMessageCopyStatus("Дождись завершения операции с черновиком, затем закрой карточку.");
      return;
    }
    const action = activityDiscardAction;
    setActivityNote("");
    setActivityType("contact");
    setActivitySaveError(null);
    setActivityDiscardAction(null);
    applyActivityDiscard(action);
  };

  const prepareFollowUpMessage = () => {
    if (
      !selected
      || !["applied", "interview", "offer"].includes(selected.status)
      || messageDraftSaveStatus === "loading"
      || (messageDraftSaveStatus === "error" && !hasMessageDraft)
    ) return;
    const text = createCareerFollowUpDraft(selected);
    messageDraftController.updateDraft(text);
    window.requestAnimationFrame(() => messageDraftInput.current?.focus());
  };

  const recordMessageAsSent = () => {
    if (!selected || !messageDraft.trim() || activitySaving) return;
    pendingRecordedFollowUpApplicationId.current = selected.id;
    requestActivityDiscard(
      selected.status === "interview"
        ? "replace-with-contact"
        : selected.status === "offer"
          ? "replace-with-offer-response"
          : "replace-with-follow-up",
    );
  };

  const copyFollowUpMessage = async () => {
    const text = messageDraft.trim();
    if (!text) return;
    try {
      await copyTextToClipboard(text);
      setMessageCopyStatus("Черновик скопирован. Проверь его перед отправкой.");
    } catch {
      messageDraftInput.current?.focus();
      messageDraftInput.current?.select();
      setMessageCopyStatus("Не удалось скопировать. Текст выделен — нажми Ctrl+C.");
    }
  };

  const downloadFollowUpCalendar = () => {
    if (!selected?.follow_up_date || isCareerApplicationClosed(selected)) return;

    try {
      const calendarInput = {
        id: selected.id,
        company: selected.company,
        job_title: selected.job_title,
        follow_up_date: selected.follow_up_date,
      };
      const file = new Blob([createCareerFollowUpCalendar(calendarInput)], {
        type: "text/calendar;charset=utf-8",
      });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = careerFollowUpCalendarFileName(calendarInput);
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
      setCalendarExportStatus("Файл календарного события скачан. Открой его, чтобы добавить дату в календарь.");
    } catch (error) {
      setCalendarExportStatus(error instanceof Error ? error.message : "Не удалось создать файл календарного события.");
    }
  };

  const downloadCareerApplicationPacket = async () => {
    if (!selected || packetExporting) return;
    const application = selected;
    const requestId = ++packetExportRequest.current;
    setPacketExporting(true);
    setPacketExport(null);

    const editorDraft = messageDraftState?.applicationId === application.id ? messageDraftState.text : null;
    try {
      const packet = await loadCareerApplicationPacket({
        api,
        application,
        editorDraft,
        editorDraftSaved: messageDraftSaveStatus === "saved",
        sourceUrl: selectedSourceUrl,
        contactUrl: selectedContactUrl,
        contactEmail: selectedContactEmailHref ? application.contact_email : null,
      });
      if (requestId !== packetExportRequest.current) return;

      const file = new Blob([packet.content], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = careerApplicationPacketFileName(application.company, application.job_title);
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
      setPacketExport({
        applicationId: application.id,
        message: packet.partial
          ? "Файл скачан, но историю, план действий или черновик удалось загрузить не полностью. Проверь карточку Entropy."
          : "Файл скачан. Черновик в нём помечен как неотправленный; Entropy ничего не отправлял.",
        error: packet.partial,
      });
    } catch (error) {
      if (requestId === packetExportRequest.current) {
        setPacketExport({
          applicationId: application.id,
          message: error instanceof Error ? error.message : "Не удалось подготовить файл карточки вакансии.",
          error: true,
        });
      }
    } finally {
      if (requestId === packetExportRequest.current) setPacketExporting(false);
    }
  };

  const closeForm = () => {
    if (saving) return;
    if (formHasUnsavedChanges) {
      if (!discardConfirmationOpen) {
        const activeElement = document.activeElement;
        discardReturnFocus.current = activeElement instanceof HTMLElement && formDialog.current?.contains(activeElement)
          ? activeElement
          : null;
      }
      setDiscardConfirmationOpen(true);
      return;
    }
    setDiscardConfirmationOpen(false);
    setFormOpen(false);
  };
  const continueEditing = () => {
    setDiscardConfirmationOpen(false);
    window.requestAnimationFrame(() => {
      const returnFocus = discardReturnFocus.current;
      if (returnFocus?.isConnected && formDialog.current?.contains(returnFocus)) returnFocus.focus();
      else formDialog.current?.querySelector<HTMLElement>("input:not(:disabled)")?.focus();
      discardReturnFocus.current = null;
    });
  };
  const discardFormAndClose = () => {
    if (saving) return;
    setDiscardConfirmationOpen(false);
    setFormOpen(false);
  };
  const closeDetails = () => requestActivityDiscard("close-details");
  const openDetails = (application: CareerApplication, trigger: HTMLElement) => {
    detailTrigger.current = trigger;
    setDeleteConfirmationOpen(false);
    setDeleteError(null);
    activityQuery.clear();
    setSelected(application);
  };

  const loadMoreControl = hasMoreApplications ? (
    <div className="career-pagination" role="group" aria-label="Загрузка остальных вакансий">
      <p>{summary
        ? `Загружено ${applications.length} из ${applicationMatchCount} найденных · всего в трекере ${totalCount}.`
        : `Загружено ${applications.length} из ${applicationMatchCount} найденных карточек.`}</p>
      {loadMoreError && <span role="alert">{loadMoreError}</span>}
      <div>
        <button className="career-secondary-button" type="button" disabled={loadingMoreApplications || loadingAllApplications || exportingApplications || exportingCalendar} onClick={() => void loadMoreApplications()}>
        {loadingMoreApplications ? "Загружаю вакансии…" : "Загрузить ещё 100"}
        </button>
        <button className="career-secondary-button" type="button" disabled={loadingMoreApplications || loadingAllApplications || exportingApplications || exportingCalendar} onClick={() => void loadAllApplications()}>
          {loadingAllApplications ? "Загружаю все вакансии…" : "Загрузить всё"}
        </button>
      </div>
    </div>
  ) : null;

  return (
    <section className="career-tracker" aria-labelledby="career-tracker-title">
      <header className="career-tracker-header">
        <div>
          <span className="career-tracker-eyebrow">ПОИСК РАБОТЫ · МОЙ ПРОЦЕСС</span>
          <h1 id="career-tracker-title">Отклики</h1>
          <p>Сохраняй вакансии и отмечай, что происходит дальше.</p>
        </div>
        <div className="career-header-actions">
          <CareerApplicationsImport
            loading={loading}
            loadError={loadError}
            loadAllForComparison={loadAllForImportComparison}
            onImportStarted={() => setImportSuccess("")}
            onImported={finishCareerImport}
          />
          <button
            className="career-secondary-button"
            type="button"
            disabled={!(summary?.total_count ?? applications.length) || exportingApplications || exportingCalendar || loadingAllApplications || loadingMoreApplications}
            aria-label="Экспортировать весь трекер в CSV"
            title="Выгружает все вакансии, независимо от текущего поиска и фильтра."
            aria-busy={exportingApplications}
            onClick={() => void exportAllApplications()}
          >
            {exportingApplications ? "Собираю CSV…" : "Экспорт CSV"}
          </button>
          <button
            className="career-secondary-button"
            type="button"
            disabled={!(summary?.total_count ?? applications.length) || exportingApplications || exportingCalendar || loadingAllApplications || loadingMoreApplications || Boolean(loadError)}
            aria-label="Экспортировать даты контактов в календарь"
            title="Скачает один файл .ics со всеми датами открытых вакансий, независимо от поиска и фильтра. Файл останется на устройстве."
            aria-busy={exportingCalendar}
            onClick={() => void exportAllFollowUpsToCalendar()}
          >
            {exportingCalendar ? "Собираю даты…" : "Даты · .ics"}
          </button>
          <button ref={addApplicationButton} className="career-primary-button" type="button" onClick={(event) => openForm(event.currentTarget)}>
            ＋ Добавить вакансию
          </button>
        </div>
      </header>
      {importSuccess && <p className="career-import-success" role="status">{importSuccess}</p>}
      {exportError && <p className="career-import-error" role="alert">Не удалось выгрузить все вакансии: {exportError}</p>}
      {calendarCollectionError && <p className="career-import-error" role="alert">Не удалось собрать календарь: {calendarCollectionError}</p>}
      {calendarCollectionStatus && <p className="career-calendar-export-status" role="status">{calendarCollectionStatus}</p>}
      {summaryError && <p className="career-summary-error" role="status">{summary ? "Не удалось обновить сводку; показано последнее успешно загруженное значение." : `Общая сводка недоступна; числа рассчитаны по ${applications.length} загруженным карточкам.`}</p>}

      <div className="career-metrics" role="group" aria-label="Сводка откликов">
        <button
          className={`career-metric ${filter === "all" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "all"}
          onClick={() => updateFilter("all")}
        >
          <span>{summary ? "Всего" : "Загружено"}</span><b>{totalCount}</b><small>{summary ? "в трекере" : "на этой странице"}</small>
        </button>
        <button
          className={`career-metric ${filter === "applied" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "applied"}
          onClick={() => updateFilter((current) => toggleCareerFilter(current, "applied"))}
        >
          <span>Отклик отправлен</span><b>{visibleCounts.applied}</b><small>этап по трекеру</small>
        </button>
        <button
          className={`career-metric ${filter === "interview" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "interview"}
          onClick={() => updateFilter((current) => toggleCareerFilter(current, "interview"))}
        >
          <span>Собеседования</span><b>{visibleCounts.interview}</b><small>этап по трекеру</small>
        </button>
        <button
          className={`career-metric ${filter === "offer" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "offer"}
          onClick={() => updateFilter((current) => toggleCareerFilter(current, "offer"))}
        >
          <span>Офферы</span><b>{visibleCounts.offer}</b><small>этап по трекеру</small>
        </button>
        <button
          className={`career-metric career-metric-follow-up ${filter === "follow_up" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "follow_up"}
          onClick={() => updateFilter((current) => toggleCareerFilter(current, "follow_up"))}
        >
          <span>Связаться</span><b>{followUpCount}</b><small>сегодня или просрочено</small>
        </button>
        <button
          className={`career-metric career-metric-upcoming ${filter === "follow_up_week" ? "selected" : ""}`}
          type="button"
          aria-pressed={filter === "follow_up_week"}
          onClick={() => updateFilter((current) => toggleCareerFilter(current, "follow_up_week"))}
        >
          <span>На неделе</span><b>{upcomingFollowUpCount}</b><small>следующие 7 дней</small>
        </button>
      </div>

      <CareerActionItemsOverview
        reloadKey={actionItemsOverviewRevision}
        onOpenApplication={openDetails}
      />

      {summary && (
        <CareerApplicationStageDistribution
          statusCounts={summary.status_counts}
          reachedStages={summary.reached_stages}
          activeFilter={filter}
          onSelectStatus={(status) => updateFilter((current) => toggleCareerFilter(current, status))}
        />
      )}

      {summary && (hasMoreApplications || search.trim() || filter !== "all") && (
        <p className="career-summary-scope">Счётчики и поиск охватывают весь трекер. Сортировка применяется к загруженным результатам; CSV включает все записи, даже при активном фильтре.</p>
      )}

      <div className="career-pipeline" role="group" aria-label="Этапы поиска работы">
        {activeStatuses.map((status) => (
          <button
            key={status}
            type="button"
            aria-pressed={filter === status}
            className={`career-stage ${filter === status ? "active" : ""}`}
            onClick={() => updateFilter((current) => toggleCareerFilter(current, status))}
          >
            <span className={`career-stage-dot stage-${status}`} />
            <span className="career-stage-label">{careerApplicationStatusMeta[status].label}</span>
            <b>{visibleCounts[status]}</b>
          </button>
        ))}
      </div>

      <CareerApplicationToolbar
        filter={filter}
        search={search}
        sortOrder={sortOrder}
        viewMode={viewMode}
        filteredCount={filtered.length}
        applicationMatchCount={applicationMatchCount}
        followUpCount={followUpCount}
        upcomingFollowUpCount={upcomingFollowUpCount}
        forcedFollowUpSort={forcedFollowUpSort}
        sortHint={sortHint}
        onSearchChange={updateSearch}
        onSortOrderChange={setSortOrder}
        onFilterChange={updateFilter}
        onViewModeChange={setViewMode}
      />

      {viewMode === "board" ? (
        <CareerApplicationBoard
          search={search}
          sortOrder={sortOrder}
          today={today}
          reloadVersion={boardReloadVersion}
          onOpen={openDetails}
          onStatusChanged={() => {
            invalidateApplicationReads();
            void refreshSummary();
          }}
        />
      ) : loadError ? (
        <div className="career-state career-error" role="alert">
          <b>Не удалось загрузить трекер</b>
          <span>{loadError}</span>
          <button type="button" onClick={() => void refresh()}>
            Повторить
          </button>
        </div>
      ) : loading ? (
        <div className="career-state" role="status" aria-live="polite">
          <span className="career-loader" />Загружаю вакансии…
        </div>
      ) : !applications.length && applicationMatchCount === 0 && (search.trim() || filter !== "all") ? (
        <div className="career-state" role="status">
          {emptyResultsMessage}
          <button type="button" onClick={() => { updateFilter("all"); updateSearch(""); }}>
            Сбросить фильтры
          </button>
        </div>
      ) : !applications.length ? (
        <div className="career-empty">
          <span className="career-empty-icon">⌕</span>
          <h2>Трекер пока пуст</h2>
          <p>Добавь вакансию, чтобы сохранить ссылку, заметки и этап поиска в одном месте.</p>
          <button className="career-primary-button" type="button" onClick={(event) => openForm(event.currentTarget)}>
            ＋ Добавить первую вакансию
          </button>
          <small>Вакансия сохранится локально в базе Entropy. Отклик отправляешь ты.</small>
        </div>
      ) : !filtered.length ? (
        <>
          <div className="career-state" role="status">
            {emptyResultsMessage}
            <button type="button" onClick={() => { updateFilter("all"); updateSearch(""); }}>
              Сбросить фильтры
            </button>
          </div>
          {loadMoreControl}
        </>
      ) : (
        <>
          <div className="career-application-list">
            {filtered.map((application) => (
              <button
                key={application.id}
                className="career-application-card"
                type="button"
                aria-label={`${application.job_title} в ${application.company}. Этап: ${careerApplicationStatusMeta[application.status].label}.${application.interest_rating ? ` Интерес: ${application.interest_rating} из 5.` : ""}${application.follow_up_date && !isCareerApplicationClosed(application) ? ` ${application.status === "offer" ? "Срок ответа" : "Следующий контакт"}: ${careerFollowUpState(application.follow_up_date, today)}.` : ""} Открыть карточку`}
                onClick={(event) => openDetails(application, event.currentTarget)}
              >
                <span className={`career-card-symbol stage-${application.status}`}>
                  {application.company.trim().slice(0, 1).toLocaleUpperCase("ru") || "В"}
                </span>
                <span className="career-card-main">
                  <span className="career-card-title">{application.job_title}</span>
                  <span className="career-card-company">
                    {application.company}{application.location ? ` · ${application.location}` : ""}
                  </span>
                  <span className="career-card-note">
                    {application.notes || "Нажми, чтобы посмотреть детали и обновить этап."}
                  </span>
                </span>
                <span className="career-card-meta">
                  <span className={`career-status-pill stage-${application.status}`}>
                    {careerApplicationStatusMeta[application.status].label}
                  </span>
                  {application.interest_rating !== null && (
                    <span className="career-interest-rating" aria-label={`Интерес ${application.interest_rating} из 5`}>
                      Интерес {application.interest_rating}/5
                    </span>
                  )}
                  {application.follow_up_date && !isCareerApplicationClosed(application) && (
                    <span className={`career-follow-up ${needsFollowUp(application, today) ? "due" : ""}`}>
                      {careerFollowUpState(application.follow_up_date, today)}
                    </span>
                  )}
                  <time dateTime={application.updated_at}>{formatCareerDate(application.updated_at)}</time>
                </span>
                <span className="career-card-chevron" aria-hidden="true">↗</span>
              </button>
            ))}
          </div>
          {loadMoreControl}
        </>
      )}

      <dialog
        className="career-dialog career-form-dialog"
        ref={formDialog}
        aria-labelledby="career-form-title"
        onCancel={(event) => { event.preventDefault(); closeForm(); }}
        onClose={() => {
          setDiscardConfirmationOpen(false);
          setFormOpen(false);
          window.requestAnimationFrame(() => formTrigger.current?.focus());
        }}
        onClick={(event) => { if (event.target === formDialog.current) closeForm(); }}
      >
        <CareerApplicationFormContent
          editing={editing}
          values={values}
          sourceMessagePrefilled={sourceMessagePrefilled}
          sourceMessageTruncated={sourceMessageTruncated}
          sourceMessageExtractedFields={sourceMessageExtractedFields}
          conversations={conversations}
          saving={saving}
          saveError={saveError}
          discardConfirmationOpen={discardConfirmationOpen}
          discardStayButton={discardStayButton}
          onValuesChange={setValues}
          onSubmit={(event) => { void save(event); }}
          onClose={closeForm}
          onContinueEditing={continueEditing}
          onDiscardAndClose={discardFormAndClose}
        />
      </dialog>

      <dialog
        className="career-dialog career-detail-dialog"
        ref={detailDialog}
        aria-labelledby={deleteConfirmationOpen ? "career-delete-title" : "career-detail-title"}
        aria-describedby={deleteConfirmationOpen ? "career-delete-warning" : undefined}
        onCancel={(event) => {
          event.preventDefault();
          if (deleting) return;
          if (deleteConfirmationOpen) cancelDeleteConfirmation();
          else closeDetails();
        }}
        onClose={() => {
          setDeleteConfirmationOpen(false);
          setSelected(null);
          window.requestAnimationFrame(() => detailTrigger.current?.focus());
        }}
        onClick={(event) => {
          if (event.target !== detailDialog.current || deleting) return;
          if (deleteConfirmationOpen) cancelDeleteConfirmation();
          else closeDetails();
        }}
      >
        {selected && deleteConfirmationOpen ? (
          <div className="career-delete-confirmation">
            <header className="career-dialog-header">
              <div>
                <span className="career-tracker-eyebrow">УДАЛЕНИЕ ОТКЛИКА</span>
                <h2 id="career-delete-title">Удалить отклик?</h2>
                <p>{selected.company} · {selected.job_title}</p>
              </div>
              <button className="career-dialog-close" type="button" onClick={cancelDeleteConfirmation} disabled={deleting} aria-label="Отменить удаление">
                ×
              </button>
            </header>
            <div className="career-delete-confirmation-body">
              <p id="career-delete-warning">Карточка отклика и вся история активности будут удалены без возможности восстановления.</p>
              <p>Связанный диалог Entropy останется. Черновик сообщения и незаписанная заметка активности будут потеряны.</p>
              {deleteError && <p className="career-form-error" role="alert">{deleteError}</p>}
              <div className="career-delete-actions">
                <button ref={deleteCancelButton} className="career-secondary-button" type="button" onClick={cancelDeleteConfirmation} disabled={deleting}>
                  Оставить отклик
                </button>
                <button className="career-discard-button" type="button" onClick={() => void deleteSelectedApplication()} disabled={deleting || messageDraftSaveStatus === "saving"}>
                  {deleting ? "Удаляю отклик…" : messageDraftSaveStatus === "saving" ? "Сохраняю черновик…" : "Удалить отклик и историю"}
                </button>
              </div>
            </div>
          </div>
        ) : selected ? (
          <div className="career-detail-content">
            <header className="career-dialog-header">
              <div>
                <span className="career-tracker-eyebrow">КАРТОЧКА ВАКАНСИИ</span>
                <h2 id="career-detail-title">{selected.job_title}</h2>
                <p>{selected.company}{selected.location ? ` · ${selected.location}` : ""}</p>
              </div>
              <button className="career-dialog-close" type="button" onClick={closeDetails} disabled={activitySaving || statusSaving || deleting || messageDraftSaveStatus === "saving"} aria-label="Закрыть карточку">
                ×
              </button>
            </header>
            <CareerApplicationDetailsFields
              application={selected}
              statuses={statuses}
              today={today}
              statusSaving={statusSaving}
              contactEmailHref={selectedContactEmailHref}
              contactUrl={selectedContactUrl}
              calendarExportStatus={calendarExportStatus}
              onStatusChange={(status) => void changeStatus(status)}
              onDownloadFollowUpCalendar={downloadFollowUpCalendar}
            />
            <div className="career-packet-export">
              <button className="career-secondary-button" type="button" onClick={() => void downloadCareerApplicationPacket()} disabled={packetExporting}>
                {packetExporting ? "Собираю файл…" : "Скачать карточку вакансии (.txt)"}
              </button>
              {packetExport?.applicationId === selected.id && (
                <p className={`career-packet-export-status${packetExport.error ? " error" : ""}`} role="status">
                  {packetExport.message}
                </p>
              )}
            </div>
            {selected.job_description ? (
              <details className="career-job-description">
                <summary>
                  <b>Описание вакансии</b>
                  <span>{selected.job_description.length.toLocaleString("ru")} знаков</span>
                </summary>
                <p>{selected.job_description}</p>
              </details>
            ) : (
              <div className="career-job-description-empty">
                <span>Текст вакансии не сохранён</span>
                <button type="button" onClick={(event) => openForm(event.currentTarget, selected, undefined, "career-job-description")}>
                  Добавить описание →
                </button>
              </div>
            )}
            <section className="career-stage-guidance" aria-labelledby="career-stage-guidance-title">
              <div className="career-stage-guidance-copy">
                <span>ПОДСКАЗКА ПО ЭТАПУ</span>
                <h3 id="career-stage-guidance-title">{careerApplicationStageGuidance[selected.status].title}</h3>
                <p>{careerApplicationStageGuidance[selected.status].description}</p>
              </div>
              {(careerApplicationActionForStatus(selected.status) || ["applied", "interview"].includes(selected.status)) && (
                <div className="career-stage-actions">
                  {careerApplicationActionForStatus(selected.status) && (
                    <button type="button" disabled={messageDraftSaveStatus === "loading" || (messageDraftSaveStatus === "error" && !hasMessageDraft)} onClick={() => {
                      const action = careerApplicationActionForStatus(selected.status);
                      if (!action) return;
                      if (action.kind === "follow_up") prepareFollowUpMessage();
                      else onAnalyzeApplication(selected, action.intent);
                    }}>
                      {careerApplicationActionForStatus(selected.status)?.label} →
                    </button>
                  )}
                  {selectedResumeAction && (
                    <button type="button" disabled={deleting} onClick={() => onAnalyzeApplication(selected, selectedResumeAction.intent)}>
                      {selectedResumeAction.label} →
                    </button>
                  )}
                  {selected.status === "interview" && (
                    <button type="button" disabled={messageDraftSaveStatus === "loading" || (messageDraftSaveStatus === "error" && !hasMessageDraft)} onClick={prepareFollowUpMessage}>
                      Подготовить письмо после интервью →
                    </button>
                  )}
                  {selected.status === "offer" && (
                    <>
                      <button type="button" disabled={messageDraftSaveStatus === "loading" || (messageDraftSaveStatus === "error" && !hasMessageDraft)} onClick={prepareFollowUpMessage}>
                        Подготовить ответ на предложение →
                      </button>
                      <button type="button" onClick={(event) => openForm(event.currentTarget, selected, undefined, "career-follow-up-date")}>
                        {selected.follow_up_date ? "Изменить срок ответа" : "Задать срок ответа"} →
                      </button>
                    </>
                  )}
                  {["applied", "interview"].includes(selected.status) && (
                    <button type="button" onClick={(event) => openForm(event.currentTarget, selected, undefined, "career-follow-up-date")}>
                      {selected.follow_up_date ? "Изменить дату контакта" : "Задать дату контакта"} →
                    </button>
                  )}
                </div>
              )}
            </section>
            {messageDraftSaveStatus === "loading" && (
              <p className="career-message-draft-loading" role="status">Загружаю черновик из локальной базы Entropy…</p>
            )}
            {messageDraftSaveStatus === "error" && !hasMessageDraft && (
              <div className="career-message-draft-load-error" role="alert">
                <span>{messageCopyStatus || "Не удалось загрузить сохранённый черновик."}</span>
                <button type="button" onClick={retryMessageDraftLoad}>Повторить загрузку</button>
              </div>
            )}
            <CareerApplicationActionItems
              applicationId={selected.id}
              applicationStatus={selected.status}
              application={selected}
              disabled={deleting}
              onItemsChanged={() => setActionItemsOverviewRevision((revision) => revision + 1)}
            />
            {hasMessageDraft && (
              <CareerApplicationMessageDraft
                applicationStatus={selected.status}
                draft={messageDraft}
                saveStatus={messageDraftSaveStatus}
                feedback={messageCopyStatus}
                contactEmailDraftHref={selectedContactEmailDraftHref}
                inputRef={messageDraftInput}
                activitySaving={activitySaving}
                onDraftChange={updateMessageDraft}
                onClose={closeMessageDraft}
                onCopy={() => void copyFollowUpMessage()}
                onRetrySave={retryMessageDraftSave}
                onRecordSent={recordMessageAsSent}
              />
            )}
            <CareerApplicationActivitySection
              activity={activity}
              activityError={activityError}
              activityLoading={activityLoading}
              formOpen={activityFormOpen}
              discardAction={activityDiscardAction}
              note={activityNote}
              type={activityType}
              saveError={activitySaveError}
              saving={activitySaving}
              statusSaving={statusSaving}
              formToggleRef={activityFormToggle}
              discardStayRef={activityDiscardStayButton}
              noteInputRef={activityNoteInput}
              onToggleForm={toggleActivityForm}
              onRefresh={activityQuery.refresh}
              onContinueEditing={continueActivityEditing}
              onDiscardDraft={discardActivityDraft}
              onSubmit={saveActivity}
              onTypeChange={setActivityType}
              onNoteChange={setActivityNote}
            />
            {selectedSourceUrl && (
              <a className="career-source-link" href={selectedSourceUrl} target="_blank" rel="noopener noreferrer">
                Открыть оригинал вакансии ↗
              </a>
            )}
            {selectedConversationId && (
              <div className="career-analysis-action">
                <button type="button" onClick={() => onOpenConversation(selectedConversationId)}>
                  Продолжить разбор: {selectedConversation?.title || "сохранённый диалог"} →
                </button>
                <small>Диалог останется в истории и будет связан с этой вакансией.</small>
              </div>
            )}
            {selected.notes ? (
              <section className="career-notes"><h3>Заметки</h3><p>{selected.notes}</p></section>
            ) : (
              <section className="career-notes career-notes-empty">
                <h3>Заметки</h3><p>Добавь вопросы работодателю или следующий шаг.</p>
              </section>
            )}
            {saveError && <p className="career-form-error" role="alert">{saveError}</p>}
            <footer className="career-dialog-footer">
              <span>Этап обновится сразу и останется в базе Entropy.</span>
              <div className="career-detail-actions">
                <button ref={deleteActionButton} className="career-discard-button" type="button" onClick={openDeleteConfirmation} disabled={saving || statusSaving || activitySaving || deleting}>
                  Удалить отклик
                </button>
                <button className="career-secondary-button" type="button" onClick={(event) => openForm(event.currentTarget, selected)} disabled={deleting}>
                  Редактировать вакансию
                </button>
              </div>
            </footer>
          </div>
        ) : null}
      </dialog>
    </section>
  );
}
