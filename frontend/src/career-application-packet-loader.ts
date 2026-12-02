import type {
  CareerApplication,
  CareerApplicationActionItem,
  CareerApplicationActivity,
} from "./api";
import { createCareerApplicationPacket, type PacketSectionState } from "./career-application-packet";

export interface CareerApplicationPacketApi {
  careerApplicationActivity: (id: string) => Promise<{ events: CareerApplicationActivity[] }>;
  careerApplicationActionItems: (id: string) => Promise<{ items: CareerApplicationActionItem[] }>;
  careerApplicationMessageDraft: (id: string) => Promise<{
    draft: { text: string } | null;
  }>;
}

export interface LoadCareerApplicationPacketOptions {
  api: CareerApplicationPacketApi;
  application: CareerApplication;
  editorDraft: string | null;
  editorDraftSaved: boolean;
  sourceUrl: string | null;
  contactUrl: string | null;
  contactEmail: string | null;
}

export interface LoadedCareerApplicationPacket {
  content: string;
  partial: boolean;
}

export async function loadCareerApplicationPacket({
  api,
  application,
  editorDraft,
  editorDraftSaved,
  sourceUrl,
  contactUrl,
  contactEmail,
}: LoadCareerApplicationPacketOptions): Promise<LoadedCareerApplicationPacket> {
  const [activityResult, actionItemsResult, messageDraftResult] = await Promise.allSettled([
    Promise.resolve().then(() => api.careerApplicationActivity(application.id)),
    Promise.resolve().then(() => api.careerApplicationActionItems(application.id)),
    Promise.resolve().then(() => api.careerApplicationMessageDraft(application.id)),
  ]);

  const activityState: PacketSectionState = activityResult.status === "fulfilled" ? "ready" : "unavailable";
  const activity = activityResult.status === "fulfilled" ? activityResult.value.events : [];
  const actionItemsState: PacketSectionState = actionItemsResult.status === "fulfilled" ? "ready" : "unavailable";
  const actionItems = actionItemsResult.status === "fulfilled" ? actionItemsResult.value.items : [];
  const savedDraft = messageDraftResult.status === "fulfilled"
    ? messageDraftResult.value.draft?.text || ""
    : "";
  const editorHasUnsavedChanges = editorDraft !== null && !editorDraftSaved;
  const messageDraft = editorHasUnsavedChanges ? editorDraft : savedDraft || editorDraft || "";
  const messageDraftSaved = Boolean(
    messageDraft
    && !editorHasUnsavedChanges
    && (editorDraftSaved || messageDraftResult.status === "fulfilled"),
  );
  const messageDraftState: PacketSectionState = messageDraftResult.status === "fulfilled" || editorDraft !== null
    ? "ready"
    : "unavailable";

  return {
    content: createCareerApplicationPacket({
      application,
      activity,
      activityState,
      actionItems,
      actionItemsState,
      messageDraft,
      messageDraftSaved,
      messageDraftState,
      sourceUrl,
      contactUrl,
      contactEmail,
    }),
    partial: activityState !== "ready"
      || actionItemsState !== "ready"
      || messageDraftState !== "ready",
  };
}
