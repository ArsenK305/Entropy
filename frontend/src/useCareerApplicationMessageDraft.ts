import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { careerApplicationRequestErrorMessage } from "./career-application-utils";
import type { CareerMessageDraftSaveStatus, CareerMessageDraftState } from "./career-message-draft";

export function useCareerApplicationMessageDraft(applicationId: string | null) {
  const [draftState, setDraftState] = useState<CareerMessageDraftState | null>(null);
  const [saveStatus, setSaveStatus] = useState<CareerMessageDraftSaveStatus>("saved");
  const [feedback, setFeedback] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const loadRequest = useRef(0);
  const writeRevision = useRef(0);
  const writeQueue = useRef<Promise<void>>(Promise.resolve());

  const draft = applicationId && draftState?.applicationId === applicationId
    ? draftState.text
    : "";
  const hasDraft = Boolean(applicationId && draftState?.applicationId === applicationId);

  const writeDraft = (targetApplicationId: string, text: string, revision: number): Promise<void> => {
    const operation = writeQueue.current
      .catch(() => undefined)
      .then(async () => {
        if (revision !== writeRevision.current) return;
        if (text.trim()) await api.saveCareerApplicationMessageDraft(targetApplicationId, text);
        else await api.deleteCareerApplicationMessageDraft(targetApplicationId);
        if (revision !== writeRevision.current) return;
        setSaveStatus("saved");
        setFeedback("");
        if (!text.trim()) {
          setDraftState((current) => current?.applicationId === targetApplicationId ? null : current);
        }
      });
    writeQueue.current = operation.catch(() => undefined);
    return operation;
  };

  useEffect(() => {
    const requestId = ++loadRequest.current;
    writeRevision.current += 1;
    if (!applicationId) {
      setDraftState(null);
      setSaveStatus("saved");
      setFeedback("");
      return () => { loadRequest.current += 1; };
    }

    setDraftState(null);
    setSaveStatus("loading");
    setFeedback("");
    void api.careerApplicationMessageDraft(applicationId)
      .then(({ draft: savedDraft }) => {
        if (requestId !== loadRequest.current) return;
        setDraftState(savedDraft ? { applicationId, text: savedDraft.text } : null);
        setSaveStatus("saved");
        setFeedback(savedDraft ? "Черновик загружен из локальной базы Entropy." : "");
      })
      .catch((error) => {
        if (requestId !== loadRequest.current) return;
        setSaveStatus("error");
        setFeedback(careerApplicationRequestErrorMessage(
          error,
          "Не удалось загрузить черновик. Повтори загрузку перед созданием нового.",
        ));
      });
    return () => {
      if (requestId === loadRequest.current) loadRequest.current += 1;
    };
  }, [applicationId, reloadKey]);

  useEffect(() => {
    if (
      !applicationId
      || !draftState
      || draftState.applicationId !== applicationId
      || saveStatus !== "dirty"
    ) return;
    const revision = writeRevision.current;
    const timeout = window.setTimeout(() => {
      if (revision !== writeRevision.current) return;
      setSaveStatus("saving");
      void writeDraft(applicationId, draftState.text, revision).catch((error) => {
        if (revision !== writeRevision.current) return;
        setSaveStatus("error");
        setFeedback(careerApplicationRequestErrorMessage(
          error,
          "Не удалось сохранить черновик. Попробуй ещё раз.",
        ));
      });
    }, 450);
    return () => window.clearTimeout(timeout);
  }, [applicationId, draftState, saveStatus]);

  const updateDraft = (text: string) => {
    if (!applicationId) return;
    writeRevision.current += 1;
    setDraftState({ applicationId, text });
    setSaveStatus("dirty");
    setFeedback("");
  };

  const removeDraft = async (
    targetApplicationId = applicationId,
    failureMessage = "Не удалось удалить черновик. Попробуй ещё раз.",
  ): Promise<boolean> => {
    if (!targetApplicationId) return false;
    const revision = ++writeRevision.current;
    setSaveStatus("saving");
    setFeedback("");
    try {
      await writeDraft(targetApplicationId, "", revision);
      return true;
    } catch (error) {
      if (revision === writeRevision.current) {
        setSaveStatus("error");
        setFeedback(careerApplicationRequestErrorMessage(error, failureMessage));
      }
      return false;
    }
  };

  const saveBeforeClose = async (failureMessage: string): Promise<boolean> => {
    if (
      !applicationId
      || !draftState
      || draftState.applicationId !== applicationId
      || saveStatus === "saved"
    ) return true;
    const revision = ++writeRevision.current;
    setSaveStatus("saving");
    try {
      await writeDraft(applicationId, draftState.text, revision);
      return true;
    } catch (error) {
      if (revision === writeRevision.current) {
        setSaveStatus("error");
        setFeedback(careerApplicationRequestErrorMessage(error, failureMessage));
      }
      return false;
    }
  };

  const retrySave = () => {
    if (!applicationId || !draftState || draftState.applicationId !== applicationId) return;
    writeRevision.current += 1;
    setSaveStatus("dirty");
    setFeedback("");
  };

  const retryLoad = () => setReloadKey((current) => current + 1);
  const invalidatePendingWrites = () => { writeRevision.current += 1; };
  const markDirtyAfterDeleteFailure = (targetApplicationId: string) => {
    if (draftState?.applicationId !== targetApplicationId) return;
    writeRevision.current += 1;
    setSaveStatus("dirty");
  };
  const forgetApplication = (targetApplicationId: string) => {
    writeRevision.current += 1;
    setDraftState((current) => current?.applicationId === targetApplicationId ? null : current);
    setSaveStatus("saved");
    setFeedback("");
  };

  return {
    draft,
    draftState,
    hasDraft,
    saveStatus,
    feedback,
    setFeedback,
    updateDraft,
    removeDraft,
    saveBeforeClose,
    retrySave,
    retryLoad,
    invalidatePendingWrites,
    markDirtyAfterDeleteFailure,
    forgetApplication,
  };
}
