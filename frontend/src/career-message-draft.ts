export type CareerMessageDraftSaveStatus = "loading" | "dirty" | "saving" | "saved" | "error";

export type CareerMessageDraftState = {
  applicationId: string;
  text: string;
};
