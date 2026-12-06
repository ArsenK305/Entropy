import { Component, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { appHref, scopedStorageKey, workspacePath } from "./demo-mode";
import { DemoLayout } from "./demo/DemoLayout";
import { EntropyAuthGate, useEntropyAuth } from "./auth/AuthGate";
import { UserManagementDialog } from "./auth/UserManagementDialog";
import { api, ApiError, type AppSnapshot, type CareerApplication, type ChatMessage, type Conversation, type ConversationHistoryCursor, type ObservabilityEvent, type Role, type Task, type TaskEvent, type Workspace } from "./api";
import CareerApplicationMatchDialog, { type CareerApplicationMatchChoices } from "./CareerApplicationMatchDialog";
import { PasswordChangeDialog } from "./PasswordChangeDialog";
import { TaskRun } from "./TaskRun";
import type { TaskFilter } from "./task-workspace-utils";
import { taskDraftForAction } from "./task-workspace-utils";
import { chatTurnProgressLabel } from "./chat-turn-progress";
import { buildCareerApplicationPrompt, careerApplicationDescriptionDraft, getCareerApplicationConversationMatch, type CareerApplicationIntent } from "./career-application-workflow";
import { clearConfirmedChatRequestIds, clearPendingChatRequestId, createChatRequestSignature, getOrCreatePendingChatRequestId, restorePendingChatRequestIds } from "./chat-request-id";
import { observabilityEventUrl } from "./observability-utils";
import { WorkspaceActivityPanel } from "./WorkspaceActivityPanel";
import { buildWorkspaceActivityItems } from "./workspace-activity";
import { createWorkspaceHistoryState, hashForRoute, isActiveWorkspaceRequest, isCareerRootLanding, restoreWorkspaceHistoryState, routeFromHash, shouldLoadConversationTranscript, shouldPushWorkspaceHistory, workspaceDocumentTitle, type WorkspaceRoute } from "./workspace-navigation";
import { WorkspaceHelpDialog, type HelpTopic } from "./WorkspaceHelpDialog";
import {
  Agent,
  CareerWelcome,
  ConversationHistoryPanel,
  GeneralWelcome,
  Message,
  MIN_OUTPUT_TOKENS,
  TokenControl,
  agentProfiles,
  type AgentId,
} from "./WorkspaceWidgets";
import {
  CAREER_CONVERSATION_PREFIX as CAREER_PREFIX,
  conversationTitle,
  isCareerConversationId as isCareerId,
  mergeConversationMessages as mergeMessages,
} from "./conversation-utils";

const ArgusDashboard = lazy(() => import("./ArgusDashboard"));
const TelegramMiniApp = lazy(() => import("./TelegramMiniApp"));
const CareerApplications = lazy(() => import("./CareerApplications"));
const MemoryCenter = lazy(() => import("./MemoryCenter"));
const TaskCenter = lazy(() => import("./TaskWorkspace"));

const MIN_TOKENS = MIN_OUTPUT_TOKENS;
const GENERAL_KEY = "entropy.conversation.general";
const CAREER_KEY = "entropy.conversation.career";
const read = (storage: Storage, key: string) => { try { return storage.getItem(scopedStorageKey(key)); } catch { return null; } };
const write = (storage: Storage, key: string, value: string | null) => { try { value ? storage.setItem(scopedStorageKey(key), value) : storage.removeItem(scopedStorageKey(key)); } catch { /* storage is optional */ } };
interface ApplicationDraftRequest {
  requestId: string;
  conversationId: string;
  sourceText: string;
  sourceTextTruncated: boolean;
  existingApplication: CareerApplication | null;
}

interface HistoryNavigationOptions {
  replace?: boolean;
  workspace?: Workspace;
  conversationId?: string | null;
  selectedTaskId?: string | null;
  rootLanding?: boolean;
  url?: string;
}

function App() {
  return <DemoLayout><EntropyAuthGate><AppRoutes /></EntropyAuthGate></DemoLayout>;
}

function AppRoutes() {
  if (workspacePath(window.location.pathname) === "/argus") {
    return <LazyView><ArgusDashboard /></LazyView>;
  }
  if (workspacePath(window.location.pathname) === "/miniapp") {
    return <LazyView><TelegramMiniApp /></LazyView>;
  }
  if (window.location.pathname.startsWith("/angel-paint/app")) {
    return <iframe title="Angel Paint" src="/angel-paint/app/index.html" style={{ position: "fixed", inset: 0, width: "100%", height: "100%", border: 0 }} />;
  }
  return <WorkspaceApp />;
}

function LazyView({ children }: { children: ReactNode }) {
  return (
    <LazyViewBoundary>
      <Suspense fallback={<div className="route-loading" role="status" aria-live="polite">Загружаю раздел…</div>}>
        {children}
      </Suspense>
    </LazyViewBoundary>
  );
}

class LazyViewBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <section className="route-load-error" role="alert">
          <p>Не удалось загрузить раздел. Проверь соединение и попробуй ещё раз.</p>
          <button type="button" onClick={() => window.location.reload()}>Обновить страницу</button>
        </section>
      );
    }
    return this.props.children;
  }
}

function WorkspaceApp() {
  const auth = useEntropyAuth();
  const rootLanding = isCareerRootLanding(workspacePath(window.location.pathname), window.location.hash);
  const careerEntry = rootLanding
    || window.location.hash === "#career"
    || window.location.hash === "#applications";
  const initialWorkspace: Workspace = careerEntry
    ? "career"
    : window.location.hash === "#chat"
      ? "general"
      : read(sessionStorage, "entropy.activeWorkspace") === "career" ? "career" : "general";
  const [isRootLanding, setIsRootLanding] = useState(rootLanding);
  const [currentRoute, setCurrentRoute] = useState<WorkspaceRoute>(() => {
    const route = routeFromHash(window.location.hash);
    return window.location.hash === hashForRoute(route)
      ? route
      : initialWorkspace === "career" ? "career" : "chat";
  });
  const tasksView = currentRoute === "tasks";
  const applicationsView = currentRoute === "applications";
  const memoryView = currentRoute === "memory";
  const [historyOpen, setHistoryOpen] = useState(false);
  const [passwordChangeOpen, setPasswordChangeOpen] = useState(false);
  const [userManagementOpen, setUserManagementOpen] = useState(false);
  const [memoryEditSourceId, setMemoryEditSourceId] = useState<string | null>(null);
  const [taskFocusMode, setTaskFocusMode] = useState(() => new URLSearchParams(window.location.search).get("focus") === "task");
  const [taskFilter, setTaskFilter] = useState<TaskFilter>("all");
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [taskLoadError, setTaskLoadError] = useState<string | null>(null);
  const [helpTopic, setHelpTopic] = useState<HelpTopic | null>(null);
  const [selectedAgent, setSelectedAgent] = useState<AgentId | null>(null);
  const helpReturnFocusRef = useRef<HTMLElement | null>(null);
  const historyDialogRef = useRef<HTMLDialogElement | null>(null);
  const historyCloseRef = useRef<HTMLButtonElement | null>(null);
  const activeViewEpochRef = useRef(0);
  const [workspace, setWorkspace] = useState<Workspace>(initialWorkspace);
  const [conversationId, setConversationId] = useState<string | null>(rootLanding ? null : read(sessionStorage, initialWorkspace === "career" ? CAREER_KEY : GENERAL_KEY));
  const [newConversation, setNewConversation] = useState(rootLanding || !read(sessionStorage, initialWorkspace === "career" ? CAREER_KEY : GENERAL_KEY));
  const [openedConversation, setOpenedConversation] = useState<Conversation | null>(null);
  const [snapshot, setSnapshot] = useState<AppSnapshot | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [olderConversations, setOlderConversations] = useState<Record<Workspace, Conversation[]>>({ general: [], career: [] });
  const [conversationHistoryCursor, setConversationHistoryCursor] = useState<Record<Workspace, ConversationHistoryCursor | null>>({ general: null, career: null });
  const [conversationHistoryHasMore, setConversationHistoryHasMore] = useState<Record<Workspace, boolean | null>>({ general: null, career: null });
  const [conversationHistoryLoading, setConversationHistoryLoading] = useState<Workspace | null>(null);
  const [conversationHistoryError, setConversationHistoryError] = useState<Record<Workspace, string | null>>({ general: null, career: null });
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activityDetailError, setActivityDetailError] = useState<string | null>(null);
  const [transcript, setTranscript] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const draftRef = useRef("");
  const updateDraft = (value: string) => {
    draftRef.current = value;
    setDraft(value);
  };
  const [sending, setSending] = useState(false);
  const [followUpTask, setFollowUpTask] = useState<Task | null>(null);
  const [taskDetail, setTaskDetail] = useState<{ task: Task; events: TaskEvent[] } | null>(null);
  const [activity, setActivity] = useState<{ task: Task; events: TaskEvent[] } | null>(null);
  const [systemEvents, setSystemEvents] = useState<ObservabilityEvent[]>([]);
  const [systemEventsLoadState, setSystemEventsLoadState] = useState<"loading" | "ready" | "error">("loading");
  const [systemEventsRetryKey, setSystemEventsRetryKey] = useState(0);
  const pendingApplicationLinkRef = useRef<{ applicationId: string; conversationId: string } | null>(null);
  const [applicationLinkError, setApplicationLinkError] = useState<string | null>(null);
  const [applicationLinkSaving, setApplicationLinkSaving] = useState(false);
  const [applicationLookupPending, setApplicationLookupPending] = useState<string | null>(null);
  const [applicationLookupError, setApplicationLookupError] = useState<{ conversationId: string; message: string; openTracker?: boolean } | null>(null);
  const [applicationMatchChoices, setApplicationMatchChoices] = useState<CareerApplicationMatchChoices | null>(null);
  const [applicationDraftRequest, setApplicationDraftRequest] = useState<ApplicationDraftRequest | null>(null);
  const [tokenLimits, setTokenLimits] = useState<Record<Role, number>>({
    entropy: Number(read(localStorage, "entropy.outputTokens.entropy")) || 1200,
    veltrics: Number(read(localStorage, "entropy.outputTokens.veltrics")) || 800,
    psyche: Number(read(localStorage, "entropy.outputTokens.psyche")) || 600,
  });
  const [hasLoadedTokenCaps, setHasLoadedTokenCaps] = useState(false);
  const [pollTick, setPollTick] = useState(0);
  const conversationRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const sendingRef = useRef(false);
  const pendingChatRequestsRef = useRef(new Map<string, string>());
  const pendingConversationIdsRef = useRef(new Set<string>());
  const pendingChatRequestsHydratedRef = useRef(false);
  if (!pendingChatRequestsHydratedRef.current) {
    restorePendingChatRequestIds(pendingChatRequestsRef.current, sessionStorage);
    pendingChatRequestsHydratedRef.current = true;
  }
  const refreshingRef = useRef(false);
  const refreshQueuedRef = useRef(false);
  const activeIdRef = useRef(conversationId);
  activeIdRef.current = conversationId;
  const activeWorkspaceRef = useRef(workspace);
  activeWorkspaceRef.current = workspace;
  const activeRouteRef = useRef(currentRoute);
  activeRouteRef.current = currentRoute;

  const navigateHistory = (route: WorkspaceRoute, options: HistoryNavigationOptions = {}) => {
    setCurrentRoute(route);
    const nextWorkspace = options.workspace
      || (route === "career" || route === "applications" ? "career" : route === "chat" ? "general" : workspace);
    const nextConversationId = "conversationId" in options ? options.conversationId ?? null : conversationId;
    const nextTaskId = "selectedTaskId" in options
      ? options.selectedTaskId ?? null
      : route === "tasks" ? selectedTaskId : null;
    const state = createWorkspaceHistoryState(
      route,
      nextWorkspace,
      nextConversationId,
      nextTaskId,
      options.rootLanding ?? false,
    );
    const method = options.replace ? "replaceState" : "pushState";
    const targetUrl = options.url ? appHref(options.url) : hashForRoute(route);
    if (!options.replace && !shouldPushWorkspaceHistory(window.location.href, targetUrl, window.history.state, state)) return;
    if (!options.replace) activeViewEpochRef.current += 1;
    window.history[method](state, "", targetUrl);
  };

  const openHelp = (topic: HelpTopic = "guide") => {
    helpReturnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setHelpTopic(topic);
  };
  const closeHelp = useCallback(() => {
    setHelpTopic(null);
    window.requestAnimationFrame(() => helpReturnFocusRef.current?.focus());
  }, []);
  const openHistory = () => setHistoryOpen(true);
  const closeHistory = () => setHistoryOpen(false);
  const closeAgentInfo = () => {
    const agentId = selectedAgent;
    setSelectedAgent(null);
    if (agentId) window.requestAnimationFrame(() => document.getElementById(`agent-${agentId}`)?.focus());
  };

  useEffect(() => {
    const routeFromLocation = rootLanding ? "career" : routeFromHash(window.location.hash);
    const knownRoute = window.location.hash === "" || hashForRoute(routeFromLocation) === window.location.hash;
    const initialRoute = knownRoute
      ? routeFromLocation
      : workspace === "career" ? "career" : "chat";
    const initialUrl = new URL(window.location.href);
    if (!knownRoute) initialUrl.hash = hashForRoute(initialRoute);
    const initialState = createWorkspaceHistoryState(
      initialRoute,
      workspace,
      conversationId,
      selectedTaskId,
      isRootLanding,
    );
    window.history.replaceState(initialState, "", initialUrl.toString());

    const onPopState = (event: PopStateEvent) => {
      activeViewEpochRef.current += 1;
      const restored = restoreWorkspaceHistoryState(event.state, window.location.hash, {
        workspace: read(sessionStorage, "entropy.activeWorkspace") === "career" ? "career" : "general",
        generalConversationId: read(sessionStorage, GENERAL_KEY),
        careerConversationId: read(sessionStorage, CAREER_KEY),
      }, window.location.pathname);
      setWorkspace(restored.workspace);
      setConversationId(restored.conversationId);
      setNewConversation(!restored.conversationId);
      setOpenedConversation(null);
      setTranscript([]);
      setIsRootLanding(restored.rootLanding);
      setCurrentRoute(restored.route);
      setTaskFocusMode(false);
      setSelectedTaskId(restored.selectedTaskId);
      setTaskDetail(null);
      setTaskLoadError(null);
      setActivity(null);
      setActivityDetailError(null);
      setFollowUpTask(null);
      updateDraft("");
      setApplicationDraftRequest(null);
      setHistoryOpen(false);
      setHelpTopic(null);
      setSelectedAgent(null);
      stickToBottomRef.current = true;
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const refresh = useCallback(async () => {
    if (refreshingRef.current) {
      refreshQueuedRef.current = true;
      return;
    }
    refreshingRef.current = true;
    setRefreshing(true);
    try {
      const data = await api.state();
      setSnapshot(data);
      setLoadError(null);
      if (!hasLoadedTokenCaps) {
        const next = { ...tokenLimits };
        (Object.keys(next) as Role[]).forEach((role) => {
          const cap = data.output_token_caps?.[role] || next[role];
          const saved = Number(read(localStorage, `entropy.outputTokens.${role}`));
          next[role] = Math.max(Math.min(MIN_TOKENS, cap), Math.min(cap, saved || cap));
        });
        setTokenLimits(next);
        setHasLoadedTokenCaps(true);
      }
      const currentId = activeIdRef.current;
      const current = currentId ? data.conversations.find((item) => item.id === currentId) : null;
      if (currentId && current) pendingConversationIdsRef.current.delete(currentId);
      const turns = data.turns.filter((turn) => turn.conversation_id === currentId).sort((a, b) => b.created_at.localeCompare(a.created_at));
      const turn = turns.find((item) => item.task_id);
      if (turn?.task_id) {
        try {
          const detail = await api.task(turn.task_id);
          if (activeIdRef.current === currentId) {
            setActivity(detail);
            setActivityDetailError(null);
          }
        } catch (error) {
          if (activeIdRef.current === currentId) {
            setActivity(null);
            setActivityDetailError(error instanceof Error ? error.message : "Не удалось загрузить подробности задачи.");
          }
        }
      } else if (!turn && activeIdRef.current === currentId) {
        setActivity(null);
        setActivityDetailError(null);
      }
      if (current && currentId && activeIdRef.current === currentId && shouldLoadConversationTranscript(activeRouteRef.current)) {
        const recent = data.messages.filter((message) => message.conversation_id === currentId);
        setTranscript((existing) => mergeMessages(existing, recent));
      }
      setPollTick((value) => value + 1);
    } catch (error) {
      const message = error instanceof DOMException && error.name === "TimeoutError"
        ? "Сервер не ответил за 10 секунд. Проверь backend и базу данных, затем повтори подключение."
        : error instanceof TypeError
        ? "Не удалось связаться с локальным сервером. Проверь, что backend Entropy запущен."
        : error instanceof Error ? error.message : "Не удалось загрузить Entropy.";
      setLoadError(message);
    }
    finally {
      refreshingRef.current = false;
      setRefreshing(false);
      if (refreshQueuedRef.current) {
        refreshQueuedRef.current = false;
        window.setTimeout(() => { void refresh(); }, 0);
      }
    }
  }, [hasLoadedTokenCaps, tokenLimits]);

  const latestTurn = snapshot?.turns.filter((turn) => turn.conversation_id === conversationId).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const busy = sending || Boolean(latestTurn && ["thinking", "delegating"].includes(latestTurn.status));
  const restoreInterruptedRequest = () => {
    if (!latestTurn || latestTurn.status !== "interrupted") return;
    updateDraft(latestTurn.request);
    window.requestAnimationFrame(() => {
      const input = inputRef.current;
      if (!input) return;
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 170)}px`;
      input.focus();
    });
  };

  useEffect(() => { void refresh(); }, [conversationId, refresh]);
  useEffect(() => {
    if (!tasksView) return;
    let cancelled = false;
    const loadSelectedTask = () => {
      if (!selectedTaskId) { setTaskDetail(null); return; }
      api.task(selectedTaskId).then((detail) => {
        if (!cancelled) { setTaskDetail(detail); setTaskLoadError(null); }
      }).catch((error: Error) => {
        if (!cancelled) { setTaskDetail(null); setTaskLoadError(error.message); }
      });
    };
    loadSelectedTask();
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void refresh();
      loadSelectedTask();
    }, 4000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [tasksView, selectedTaskId, refresh]);
  useEffect(() => {
    if (tasksView && !selectedTaskId && snapshot?.tasks[0]) setSelectedTaskId(snapshot.tasks[0].id);
  }, [tasksView, selectedTaskId, snapshot]);
  useEffect(() => {
    if (
      !conversationId
      || !shouldLoadConversationTranscript(
        currentRoute,
        pendingConversationIdsRef.current.has(conversationId),
      )
    ) return;
    let cancelled = false;
    api.messages(conversationId).then(({ conversation, messages }) => {
      if (!cancelled && activeIdRef.current === conversationId && activeRouteRef.current === currentRoute) {
        clearConfirmedChatRequestIds(
          pendingChatRequestsRef.current,
          messages,
          sessionStorage,
        );
        setOpenedConversation(conversation);
        setTranscript(messages);
      }
    }).catch((error: Error) => {
      if (!cancelled && activeIdRef.current === conversationId && activeRouteRef.current === currentRoute) {
        setTranscript([{ id: `error-${Date.now()}`, conversation_id: conversationId, speaker: "Entropy", body: error.message }]);
      }
    });
    return () => { cancelled = true; };
  }, [conversationId, currentRoute]);
  useEffect(() => {
    const timer = busy ? window.setInterval(() => { if (!document.hidden) void refresh(); }, 3000) : null;
    const onVisible = () => { if (!document.hidden) void refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { if (timer !== null) window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [refresh, busy]);

  useEffect(() => {
    let cancelled = false;
    let requestInFlight = false;
    const loadSystemEvents = () => {
      if (document.hidden || requestInFlight) return;
      requestInFlight = true;
      api.observability().then((data) => {
        if (!cancelled) {
          setSystemEvents(data.events);
          setSystemEventsLoadState("ready");
        }
      }).catch(() => {
        if (!cancelled) setSystemEventsLoadState("error");
      }).finally(() => {
        requestInFlight = false;
      });
    };
    loadSystemEvents();
    const timer = window.setInterval(loadSystemEvents, 5000);
    document.addEventListener("visibilitychange", loadSystemEvents);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", loadSystemEvents);
    };
  }, [systemEventsRetryKey]);

  useEffect(() => {
    write(sessionStorage, "entropy.activeWorkspace", workspace);
    if (conversationId || !isRootLanding) write(sessionStorage, workspace === "career" ? CAREER_KEY : GENERAL_KEY, conversationId);
    const currentConversation = snapshot?.conversations.find((item) => item.id === conversationId)
      || (openedConversation?.id === conversationId ? openedConversation : undefined);
    document.title = window.location.pathname === "/argus"
      ? "Argus — Entropy"
      : `${workspaceDocumentTitle(workspace, newConversation, conversationId, currentConversation ? conversationTitle(currentConversation) : null, currentRoute)} — Entropy`;
  }, [workspace, conversationId, snapshot, openedConversation, currentRoute, newConversation]);

  useEffect(() => {
    const conversation = conversationRef.current;
    if (conversation && stickToBottomRef.current) conversation.scrollTop = conversation.scrollHeight;
  }, [transcript, sending]);

  const allConversations = useMemo(() => {
    const byId = new Map<string, Conversation>();
    [...olderConversations.general, ...olderConversations.career, ...(snapshot?.conversations || [])]
      .forEach((conversation) => byId.set(conversation.id, conversation));
    return [...byId.values()].sort((left, right) =>
      right.updated_at.localeCompare(left.updated_at) || right.id.localeCompare(left.id),
    );
  }, [snapshot, olderConversations]);
  const visibleConversations = useMemo(() => allConversations.filter((item) => isCareerId(item.id) === (workspace === "career")), [allConversations, workspace]);
  const selectedConversation = allConversations.find((item) => item.id === conversationId)
    || (openedConversation?.id === conversationId ? openedConversation : undefined);
  const caps = snapshot?.output_token_caps || { entropy: 1200, veltrics: 800, psyche: 600 };

  const loadOlderConversations = async () => {
    const targetWorkspace = workspace;
    if (conversationHistoryLoading) return;
    setConversationHistoryLoading(targetWorkspace);
    setConversationHistoryError((current) => ({ ...current, [targetWorkspace]: null }));
    try {
      const workspaceConversations = allConversations.filter((item) => isCareerId(item.id) === (targetWorkspace === "career"));
      const oldest = workspaceConversations[workspaceConversations.length - 1];
      const cursor = conversationHistoryCursor[targetWorkspace]
        || (oldest ? { updated_at: oldest.updated_at, id: oldest.id } : null);
      const page = await api.conversationHistory(targetWorkspace, cursor);
      setOlderConversations((current) => {
        const known = new Set([...allConversations, ...current[targetWorkspace]].map((item) => item.id));
        const additions = page.conversations.filter((item) => !known.has(item.id));
        return { ...current, [targetWorkspace]: [...current[targetWorkspace], ...additions] };
      });
      setConversationHistoryCursor((current) => ({ ...current, [targetWorkspace]: page.next_cursor }));
      setConversationHistoryHasMore((current) => ({ ...current, [targetWorkspace]: page.has_more }));
    } catch (error) {
      setConversationHistoryError((current) => ({
        ...current,
        [targetWorkspace]: error instanceof Error ? error.message : "Не удалось загрузить старые диалоги.",
      }));
    } finally {
      setConversationHistoryLoading(null);
    }
  };
  const canLoadOlderConversations = conversationHistoryHasMore[workspace]
    ?? (snapshot?.conversations.length === 30);

  const navigateToMemory = (initialEditSourceId: string | null = null) => {
    setMemoryEditSourceId(initialEditSourceId);
    setIsRootLanding(false);
    setTaskFocusMode(false);
    navigateHistory("memory");
  };
  const openMemory = () => navigateToMemory();
  const openCareerProfile = () => navigateToMemory("career-profile");
  const leaveMemory = () => {
    setMemoryEditSourceId(null);
    navigateHistory(workspace === "career" ? "career" : "chat");
  };

  const leaveApplications = () => {
    navigateHistory(workspace === "career" ? "career" : "chat");
  };
  const openActivityComposer = () => {
    if (applicationsView) leaveApplications();
    if (workspace === "career" && !draft.trim()) {
      updateDraft("Вставь описание вакансии — подготовлю разбор соответствия и честный черновик отклика.");
    }
    window.requestAnimationFrame(() => {
      const input = inputRef.current;
      if (!input) return;
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 170)}px`;
      input.focus();
    });
  };
  const showApplications = (
    linkConversationId: string | null,
    sourceDraft = { text: "", truncated: false },
    existingApplication: CareerApplication | null = null,
  ) => {
    setApplicationLookupError(null);
    setApplicationMatchChoices(null);
    setIsRootLanding(false);
    setApplicationDraftRequest(linkConversationId
      ? {
        requestId: crypto.randomUUID(),
        conversationId: linkConversationId,
        sourceText: sourceDraft.text,
        sourceTextTruncated: sourceDraft.truncated,
        existingApplication,
      }
      : null);
    let nextConversationId = conversationId;
    if (workspace !== "career") {
      const careerConversationId = read(sessionStorage, CAREER_KEY);
      nextConversationId = careerConversationId;
      setConversationId(careerConversationId);
      setNewConversation(!careerConversationId);
      setTranscript([]);
      setActivity(null);
      setActivityDetailError(null);
      setFollowUpTask(null);
      stickToBottomRef.current = true;
    }
    setWorkspace("career");
    setTaskFocusMode(false);
    navigateHistory("applications", { workspace: "career", conversationId: nextConversationId });
  };
  const openApplications = () => showApplications(null);
  const openApplicationsForConversation = async (linkConversationId: string) => {
    if (applicationLookupPending === linkConversationId) return;
    const requestRoute = activeRouteRef.current;
    setApplicationLookupPending(linkConversationId);
    setApplicationLookupError(null);
    setApplicationMatchChoices(null);
    try {
      const page = await api.careerApplications(null, {
        conversation_id: linkConversationId,
        limit: 2,
      });
      if (activeIdRef.current !== linkConversationId || activeRouteRef.current !== requestRoute) return;
      const match = getCareerApplicationConversationMatch(page);
      if (match.kind === "multiple") {
        setApplicationMatchChoices({
          conversationId: linkConversationId,
          count: match.count,
          applications: match.applications,
        });
        return;
      }
      if (match.kind === "inconsistent") {
        throw new Error("Нашлась связанная карточка, но её не удалось загрузить. Повтори проверку.");
      }
      const existingApplication = match.kind === "single" ? match.application : null;
      showApplications(
        linkConversationId,
        existingApplication ? { text: "", truncated: false } : careerApplicationDescriptionDraft(transcript),
        existingApplication,
      );
    } catch (error) {
      if (activeIdRef.current !== linkConversationId || activeRouteRef.current !== requestRoute) return;
      setApplicationLookupError({
        conversationId: linkConversationId,
        message: error instanceof Error
          ? `Не удалось проверить связь с трекером: ${error.message}`
          : "Не удалось проверить связь с трекером. Повтори попытку.",
      });
    } finally {
      setApplicationLookupPending((current) => current === linkConversationId ? null : current);
    }
  };
  const openMatchedApplication = (application: CareerApplication) => {
    const choices = applicationMatchChoices;
    if (!choices) return;
    showApplications(choices.conversationId, { text: "", truncated: false }, application);
  };
  const switchWorkspace = async (next: Workspace) => {
    if (next === workspace) {
      if (tasksView) leaveTasks();
      else if (applicationsView) leaveApplications();
      else if (memoryView) leaveMemory();
      else return;
      inputRef.current?.focus();
      return;
    }
    setIsRootLanding(false);
    setWorkspace(next);
    setConversationId(read(sessionStorage, next === "career" ? CAREER_KEY : GENERAL_KEY));
    setNewConversation(!read(sessionStorage, next === "career" ? CAREER_KEY : GENERAL_KEY));
    setTranscript([]);
    stickToBottomRef.current = true;
    setActivity(null);
    setActivityDetailError(null);
    setFollowUpTask(null);
    setTaskFocusMode(false);
    navigateHistory(next === "career" ? "career" : "chat", {
      workspace: next,
      conversationId: read(sessionStorage, next === "career" ? CAREER_KEY : GENERAL_KEY),
    });
    inputRef.current?.focus();
  };

  const selectConversation = async (conversation: Conversation) => {
    setIsRootLanding(false);
    const nextWorkspace: Workspace = isCareerId(conversation.id) ? "career" : "general";
    setWorkspace(nextWorkspace);
    setConversationId(conversation.id);
    setOpenedConversation(conversation);
    setNewConversation(false);
    setTranscript([]);
    stickToBottomRef.current = true;
    setActivity(null);
    setActivityDetailError(null);
    setFollowUpTask((current) => current?.conversation_id === conversation.id ? current : null);
    navigateHistory(nextWorkspace === "career" ? "career" : "chat", {
      workspace: nextWorkspace,
      conversationId: conversation.id,
    });
  };

  const openCareerConversation = (conversationId: string) => {
    const conversation = visibleConversations.find((item) => item.id === conversationId)
      || { id: conversationId, title: "", created_at: "", updated_at: "" };
    void selectConversation(conversation);
  };

  const analyzeCareerApplication = (application: CareerApplication, intent: CareerApplicationIntent) => {
    const prompt = buildCareerApplicationPrompt(application, intent);
    const conversationId = `${CAREER_PREFIX}${crypto.randomUUID()}`;

    pendingConversationIdsRef.current.add(conversationId);
    setIsRootLanding(false);
    setWorkspace("career");
    setConversationId(conversationId);
    setNewConversation(true);
    setTranscript([]);
    setActivity(null);
    setActivityDetailError(null);
    setFollowUpTask(null);
    setTaskFocusMode(false);
    pendingApplicationLinkRef.current = { applicationId: application.id, conversationId };
    setApplicationLinkError(null);
    updateDraft(prompt);
    stickToBottomRef.current = true;
    navigateHistory("career", { workspace: "career", conversationId });
    window.requestAnimationFrame(() => {
      const input = inputRef.current;
      if (!input) return;
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 170)}px`;
      input.focus();
      input.setSelectionRange(prompt.length, prompt.length);
    });
  };

  const saveApplicationConversationLink = async (targetConversationId: string) => {
    const pendingLink = pendingApplicationLinkRef.current;
    if (!pendingLink || pendingLink.conversationId !== targetConversationId) return;
    setApplicationLinkSaving(true);
    setApplicationLinkError(null);
    try {
      await api.updateCareerApplication(pendingLink.applicationId, { conversation_id: targetConversationId });
      if (pendingApplicationLinkRef.current === pendingLink) pendingApplicationLinkRef.current = null;
    } catch {
      setApplicationLinkError("Диалог создан, но связь с вакансией не сохранилась. Повтори попытку или свяжи диалог через редактирование карточки.");
    } finally {
      setApplicationLinkSaving(false);
    }
  };

  const retryApplicationConversationLink = () => {
    const pendingLink = pendingApplicationLinkRef.current;
    if (pendingLink) void saveApplicationConversationLink(pendingLink.conversationId);
  };

  const startNew = () => {
    setIsRootLanding(false);
    setConversationId(null);
    setOpenedConversation(null);
    setNewConversation(true);
    setTranscript([]);
    stickToBottomRef.current = true;
    setActivity(null);
    setActivityDetailError(null);
    setFollowUpTask(null);
    updateDraft("");
    navigateHistory(workspace === "career" ? "career" : "chat", { conversationId: null });
    inputRef.current?.focus();
  };

  const openHome = () => {
    setWorkspace("career");
    setConversationId(null);
    setOpenedConversation(null);
    setNewConversation(true);
    setTranscript([]);
    setFollowUpTask(null);
    updateDraft("");
    setIsRootLanding(true);
    navigateHistory("career", {
      workspace: "career",
      conversationId: null,
      rootLanding: true,
      url: "/",
    });
  };

  const send = async (text = draft) => {
    const message = text.trim();
    if (!message || sendingRef.current) return;
    sendingRef.current = true;
    stickToBottomRef.current = true;
    setIsRootLanding(false);
    setSending(true);
    const requestWorkspace = workspace;
    const requestRoute: WorkspaceRoute = requestWorkspace === "career" ? "career" : "chat";
    const requestViewEpoch = activeViewEpochRef.current;
    const requestedId = conversationId || (workspace === "career"
      ? `${CAREER_PREFIX}${crypto.randomUUID()}`
      : crypto.randomUUID());
    if (newConversation || !conversationId) {
      pendingConversationIdsRef.current.add(requestedId);
    }
    setConversationId(requestedId);
    write(sessionStorage, requestWorkspace === "career" ? CAREER_KEY : GENERAL_KEY, requestedId);
    setNewConversation(false);
    const pendingMessageId = `pending-${Date.now()}`;
    setTranscript((current) => [...current, { id: pendingMessageId, conversation_id: requestedId || "", speaker: "Kars", body: message }]);
    updateDraft("");
    setActivity(null);
    setActivityDetailError(null);
    const continuingTask = followUpTask?.conversation_id === requestedId ? followUpTask : null;
    const requestPayload = {
      message,
      conversation_id: requestedId,
      workspace: requestWorkspace,
      output_token_limits: tokenLimits,
      ...(requestWorkspace === "career" ? { timezone_offset_minutes: new Date().getTimezoneOffset() } : {}),
      ...(continuingTask ? { follow_up_task_id: continuingTask.id } : {}),
    };
    const requestSignature = await createChatRequestSignature(requestPayload);
    const clientRequestId = getOrCreatePendingChatRequestId(
      pendingChatRequestsRef.current,
      requestSignature,
      () => crypto.randomUUID(),
      sessionStorage,
    );
    let responseConversationId = requestedId;
    const requestIsActive = () => isActiveWorkspaceRequest(
      {
        workspace: activeWorkspaceRef.current,
        route: activeRouteRef.current,
        conversationId: activeIdRef.current,
        epoch: activeViewEpochRef.current,
      },
      { workspace: requestWorkspace, route: requestRoute, conversationId: requestedId, epoch: requestViewEpoch },
      responseConversationId,
    );
    Object.entries(tokenLimits).forEach(([role, amount]) => write(localStorage, `entropy.outputTokens.${role}`, String(amount)));
    let requestAccepted = false;
    try {
      const result = await api.send({ ...requestPayload, request_id: clientRequestId });
      requestAccepted = true;
      responseConversationId = result.conversation_id;
      if (requestIsActive()) setConversationId(result.conversation_id);
      await saveApplicationConversationLink(result.conversation_id);
      if (continuingTask && requestIsActive()) setFollowUpTask(null);
      if (requestIsActive()) {
        navigateHistory(requestRoute, {
          replace: true,
          workspace: requestWorkspace,
          conversationId: result.conversation_id,
        });
      }
      await refresh();
      const { conversation, messages } = await api.messages(result.conversation_id);
      pendingConversationIdsRef.current.delete(requestedId);
      pendingConversationIdsRef.current.delete(result.conversation_id);
      if (requestIsActive()) {
        clearConfirmedChatRequestIds(
          pendingChatRequestsRef.current,
          messages,
          sessionStorage,
        );
        setOpenedConversation(conversation);
        setTranscript(messages);
      }
    } catch (error) {
      if (
        error instanceof ApiError
        && error.requestSaved === true
      ) {
        clearPendingChatRequestId(pendingChatRequestsRef.current, requestSignature, clientRequestId, sessionStorage);
      }
      if (requestIsActive()) {
        let showLocalError = true;
        if (!requestAccepted && error instanceof ApiError && error.requestSaved && error.conversationId) {
          responseConversationId = error.conversationId;
          if (requestIsActive()) {
            setConversationId(error.conversationId);
            navigateHistory(requestRoute, {
              replace: true,
              workspace: requestWorkspace,
              conversationId: error.conversationId,
            });
          }
          try {
            const { conversation, messages } = await api.messages(error.conversationId);
            pendingConversationIdsRef.current.delete(error.conversationId);
            if (requestIsActive()) {
              setOpenedConversation(conversation);
              setTranscript(messages);
              showLocalError = error.turnFailed !== true;
            }
          } catch {
            // Keep the submission error visible if the saved conversation cannot be reloaded.
          }
        }
        const definitelyNotSaved = error instanceof ApiError
          && (error.requestSaved === false || (error.status >= 400 && error.status < 500));
        const submissionOutcomeUnknown = !requestAccepted && (
          !(error instanceof ApiError)
          || (error.status >= 500 && error.requestSaved == null)
        );
        if (submissionOutcomeUnknown) {
          navigateHistory(requestRoute, {
            replace: true,
            workspace: requestWorkspace,
            conversationId: requestedId,
          });
        }
        if (
          !requestAccepted
          && (definitelyNotSaved || submissionOutcomeUnknown)
          && !draftRef.current.trim()
        ) {
          setTranscript((current) => current.filter((item) => item.id !== pendingMessageId));
          updateDraft(message);
        }
        if (showLocalError) {
          const errorMessage = submissionOutcomeUnknown
            ? `${(error as Error).message} Если повторяешь запрос, отправь тот же текст в тот же диалог: сервер распознает идентификатор и не создаст второй ход.`
            : (error as Error).message;
          setTranscript((current) => [...current, { id: `error-${Date.now()}`, conversation_id: responseConversationId || requestedId || "", speaker: "Entropy", body: errorMessage }]);
        }
      }
    } finally {
      sendingRef.current = false;
      setSending(false);
      if (requestIsActive()) inputRef.current?.focus();
    }
  };

  const setToken = (role: Role, value: number) => {
    const cap = caps[role] || 1200;
    const minimum = Math.min(MIN_TOKENS, cap);
    const bounded = Math.max(minimum, Math.min(cap, Math.round(value)));
    setTokenLimits((current) => ({ ...current, [role]: bounded }));
    write(localStorage, `entropy.outputTokens.${role}`, String(bounded));
  };

  const openTasksCenter = (id?: string) => {
    const nextId = id || snapshot?.tasks[0]?.id || null;
    setTaskFocusMode(false);
    setSelectedTaskId(nextId);
    setTaskDetail(null);
    setTaskLoadError(null);
    setTaskFilter("all");
    navigateHistory("tasks", { selectedTaskId: nextId });
  };
  const selectTaskInCenter = (id: string | null) => {
    setSelectedTaskId(id);
    setTaskDetail(null);
    setTaskLoadError(null);
    navigateHistory("tasks", { replace: true, selectedTaskId: id });
  };
  const leaveTasks = () => {
    setTaskFocusMode(false);
    navigateHistory(workspace === "career" ? "career" : "chat");
  };
  const continueTaskConversation = (task: Task) => {
    const conversation = snapshot?.conversations.find((item) => item.id === task.conversation_id)
      || { id: task.conversation_id, title: "", created_at: "", updated_at: "" };
    const retryDraft = taskDraftForAction(task);
    setTaskDetail(null);
    updateDraft(retryDraft);
    void selectConversation(conversation);
    window.requestAnimationFrame(() => {
      const input = inputRef.current;
      if (!input) return;
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 170)}px`;
      input.focus();
      input.setSelectionRange(retryDraft.length, retryDraft.length);
    });
  };
  const openTaskConversation = (conversationId: string) => {
    const conversation = snapshot?.conversations.find((item) => item.id === conversationId)
      || { id: conversationId, title: "", created_at: "", updated_at: "" };
    void selectConversation(conversation);
  };
  const tasks = snapshot?.tasks || [];
  const live = snapshot?.mode === "openai-live";
  const hasMessages = transcript.length > 0;
  const activityItems = buildWorkspaceActivityItems({
    taskActivity: activity,
    systemEvents,
    tasks,
  });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey && !event.altKey && event.key.toLowerCase() === "k") { event.preventDefault(); startNew(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [workspace, helpTopic]);

  useEffect(() => {
    const dialog = historyDialogRef.current;
    if (!dialog) return;
    if (historyOpen && !dialog.open) {
      dialog.showModal();
      historyCloseRef.current?.focus();
    } else if (!historyOpen && dialog.open) {
      dialog.close();
    }
  }, [historyOpen]);


  return <div className={`app-shell ${workspace === "career" ? "workspace-career" : ""} ${tasksView ? "tasks-open" : ""} ${applicationsView ? "applications-open" : ""} ${memoryView ? "memory-open" : ""} ${tasksView && taskFocusMode ? "tasks-focus" : ""}`} id="app-shell">
    <aside className="sidebar">
        <a className="brand" href={appHref("/")} onClick={(event) => { event.preventDefault(); openHome(); }} aria-label="Entropy home"><span className="brand-mark"><span /><span /><span /></span><span>entropy<span className="brand-period">.</span></span></a>
      <button className="new-chat" type="button" onClick={startNew} aria-keyshortcuts="Control+K"><span className="plus">＋</span><span className="new-chat-label">{workspace === "career" ? "Новый разбор" : "Новый диалог"}</span><kbd>Ctrl K</kbd></button>
      <div className="side-label">РАЗДЕЛЫ</div>
      <nav className="main-nav" aria-label="Workspace">
        <a className={`nav-item ${workspace === "general" && !tasksView && !applicationsView && !memoryView ? "active" : ""}`} href="#chat" onClick={(event) => { event.preventDefault(); void switchWorkspace("general"); }}><span className="nav-icon">◈</span> Диалог <span className="nav-dot" /></a>
        <a className={`nav-item ${workspace === "career" && !tasksView && !applicationsView && !memoryView ? "active" : ""}`} href="#career" onClick={(event) => { event.preventDefault(); void switchWorkspace("career"); }}><span className="nav-icon">⌕</span> Поиск работы</a>
        <a className={`nav-item ${applicationsView ? "active" : ""}`} href="#applications" onClick={(event) => { event.preventDefault(); openApplications(); }}><span className="nav-icon">▣</span> Отклики</a>
        <a className={`nav-item ${tasksView ? "active" : ""}`} href="#tasks" onClick={(event) => { event.preventDefault(); openTasksCenter(); }}><span className="nav-icon">▤</span> Задачи Veltrics <span className="nav-count">{tasks.length}</span></a>
        <a className="nav-item" href={appHref("/angel-paint/app/")}><span className="nav-icon">♡</span> Angel Paint</a>
        <button className={`nav-item memory-nav-item ${memoryView ? "active" : ""}`} type="button" aria-current={memoryView ? "page" : undefined} onClick={openMemory}><span className="nav-icon">⌘</span> Память <span className="soon">локально</span></button>
      </nav>
      <div className="sidebar-history"><div className="history-heading"><span className="side-label">{workspace === "career" ? "НЕДАВНИЕ РАЗБОРЫ" : "ДИАЛОГИ"}</span><span className="history-count">{visibleConversations.length}</span></div>
        <ConversationHistoryPanel workspace={workspace} conversations={visibleConversations} activeId={conversationId} canLoadMore={canLoadOlderConversations} loading={conversationHistoryLoading === workspace} disabled={conversationHistoryLoading !== null} error={conversationHistoryError[workspace]} onSelect={(item) => { void selectConversation(item); }} onLoadMore={() => void loadOlderConversations()} />
      </div>
      <div className="side-label agents-label">КОМАНДА <span className={`live-dot ${live ? "" : "demo"}`} role="img" aria-label={live ? "Модель API подключена" : "Демо-режим без вызова модели"} title={live ? "Модель API подключена" : "Демо-режим без вызова модели"} /></div>
      <div className="agent-list">
        <Agent id="entropy" initials="E" subtitle="Оркестратор" type="entropy-avatar" stateText={live ? "API" : "DEMO"} selected={selectedAgent === "entropy"} onClick={() => setSelectedAgent((current) => current === "entropy" ? null : "entropy")} />
        <Agent id="veltrics" initials="V" subtitle="Разработчик" type="veltrics-avatar" stateText={live ? "API" : "DEMO"} selected={selectedAgent === "veltrics"} onClick={() => setSelectedAgent((current) => current === "veltrics" ? null : "veltrics")} />
        <Agent id="ophira" initials="O" subtitle="Исследователь" type="ophira-avatar" dim selected={selectedAgent === "ophira"} onClick={() => setSelectedAgent((current) => current === "ophira" ? null : "ophira")} />
        <Agent id="psyche" initials="Ψ" subtitle="Проверка после handoff" type="psyche-avatar" stateText={live ? "REVIEW" : "DEMO"} selected={selectedAgent === "psyche"} onClick={() => setSelectedAgent((current) => current === "psyche" ? null : "psyche")} />
      </div>
      <section className="agent-detail-panel" id="agent-detail-panel" aria-labelledby="agent-detail-title" hidden={!selectedAgent}>
        {selectedAgent && <>
          <div className="agent-detail-heading"><b id="agent-detail-title">{agentProfiles[selectedAgent].name}</b><button type="button" onClick={closeAgentInfo} aria-label="Закрыть описание агента">×</button></div>
          <p>{agentProfiles[selectedAgent].description}</p>
          <small>{live ? agentProfiles[selectedAgent].liveStatus : agentProfiles[selectedAgent].demoStatus}</small>
          {agentProfiles[selectedAgent].action && <button className="agent-detail-action" type="button" onClick={() => {
            const action = agentProfiles[selectedAgent].action;
            setSelectedAgent(null);
            if (action === "chat") void switchWorkspace("general");
            else {
              openTasksCenter();
              window.requestAnimationFrame(() => document.querySelector<HTMLElement>(".tasks-page h1")?.focus());
            }
          }}>{agentProfiles[selectedAgent].action === "chat" ? "Перейти к диалогу →" : "Открыть задачи →"}</button>}
        </>}
      </section>
    <div className="sidebar-bottom"><div className="mode-card"><span className="mode-indicator" /><div><b>{live ? "Live-режим" : "Локальный демо-режим"}</b><small>{live ? `${snapshot?.model || "OpenAI"} · внешние запросы могут тарифицироваться` : "данные остаются на этом ПК"}</small></div><button className="info" type="button" onClick={() => openHelp("connection")} title="Пояснение о подключении" aria-label="Пояснение о подключении">i</button></div><div className="profile"><div className="profile-avatar">{auth.user ? auth.user.username.slice(0, 1).toUpperCase() : "K"}</div><div className="profile-name">{auth.user?.username ?? "Kars"}<small>{auth.user?.is_admin ? "Администратор" : auth.enabled ? "Пользователь" : "Владелец системы"}</small></div><details className="profile-menu"><summary className="more-button" aria-label="Открыть меню профиля" title="Меню профиля">···</summary><div className="profile-menu-popover"><button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); openHelp(); }}>Справка Entropy</button><a href={appHref("/argus")}>События Argus ↗</a><button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); void refresh(); }}>Обновить данные</button>{auth.enabled && auth.user?.is_admin && <button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); setUserManagementOpen(true); }}>Пользователи и модули</button>}{auth.enabled && <><button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); setPasswordChangeOpen(true); }}>Сменить пароль</button><button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); void auth.logout().catch(() => window.location.reload()); }}>Выйти из Entropy</button></>}</div></details></div></div>
    </aside>

    <dialog className="mobile-history-dialog" ref={historyDialogRef} aria-labelledby="mobile-history-title" onClose={() => setHistoryOpen(false)} onClick={(event) => { if (event.target === event.currentTarget) closeHistory(); }}>
      <div className="mobile-history-header"><div><span>ENTROPY WORKSPACE</span><h2 id="mobile-history-title">{workspace === "career" ? "История разборов" : "История диалогов"}</h2></div><button ref={historyCloseRef} type="button" aria-label="Закрыть историю" onClick={closeHistory}>×</button></div>
      <div className="mobile-history-body">
        <ConversationHistoryPanel workspace={workspace} conversations={visibleConversations} activeId={conversationId} canLoadMore={canLoadOlderConversations} loading={conversationHistoryLoading === workspace} disabled={conversationHistoryLoading !== null} error={conversationHistoryError[workspace]} onSelect={(item) => { closeHistory(); void selectConversation(item); }} onLoadMore={() => void loadOlderConversations()} />
      </div>
    </dialog>

    <main className="main-area">
      <header className="topbar">
        <div className="breadcrumb"><span>Рабочее пространство</span><span className="slash">/</span><span>{memoryView ? "Контекст" : tasksView ? "Задачи" : workspace === "career" ? "Модули" : "Диалоги"}</span><span className="slash">/</span><b>{memoryView ? "Память" : tasksView ? "Veltrics" : applicationsView ? "Отклики" : workspace === "career" ? "Поиск работы" : conversationId ? conversationTitle(selectedConversation) : "Новый диалог"}</b></div>
        <nav className="compact-workspace-switcher" aria-label="Основные разделы Entropy"><button type="button" aria-current={!tasksView && !applicationsView && !memoryView && workspace === "general" ? "page" : undefined} onClick={() => void switchWorkspace("general")}>Диалог</button><button type="button" aria-label="Поиск работы" aria-current={!tasksView && !applicationsView && !memoryView && workspace === "career" ? "page" : undefined} onClick={() => void switchWorkspace("career")}>Работа</button><button type="button" aria-current={applicationsView ? "page" : undefined} onClick={() => openApplications()}>Отклики</button><button type="button" aria-current={tasksView ? "page" : undefined} onClick={() => openTasksCenter()}>Задачи{tasks.length > 0 && <span className="mobile-task-count">{tasks.length}</span>}</button><button type="button" aria-current={memoryView ? "page" : undefined} onClick={openMemory}>Память</button></nav><button className="mobile-history-button" type="button" aria-haspopup="dialog" aria-expanded={historyOpen} onClick={openHistory}>История</button>
        {!tasksView && !applicationsView && !memoryView && <button className="mobile-new-chat" type="button" onClick={startNew} aria-label={workspace === "career" ? "Новый разбор" : "Новый диалог"} title={workspace === "career" ? "Новый разбор" : "Новый диалог"}>＋</button>}
        <div className="top-actions"><span className="demo-pill"><i />{live ? (snapshot?.model || "OPENAI API").toUpperCase() : "DEMO MODE"}</span>
          <details className="token-settings"><summary aria-label="Настроить лимиты ответа модели"><span>Токены</span><b>{tokenLimits.entropy} / {tokenLimits.veltrics} / {tokenLimits.psyche}</b></summary><div className="token-popover"><TokenControl role="entropy" cap={caps.entropy} value={tokenLimits.entropy} onChange={setToken} /><small>Жёсткий предел из окружения: <b>{caps.entropy}</b></small><TokenControl role="veltrics" cap={caps.veltrics} value={tokenLimits.veltrics} onChange={setToken} /><small>Жёсткий предел из окружения: <b>{caps.veltrics}</b></small><TokenControl role="psyche" cap={caps.psyche} value={tokenLimits.psyche} onChange={setToken} /><small>Жёсткий предел из окружения: <b>{caps.psyche}</b></small><p>Минимум — 300 выходных токенов. Psyche вызывается только после handoff; это верхний предел, а не целевой объём.</p></div></details><button className="icon-button" type="button" title="Справка Entropy" aria-label="Открыть справку Entropy" onClick={() => openHelp()}>?</button><div className="top-avatar">{auth.user ? auth.user.username.slice(0, 1).toUpperCase() : "K"}</div>
        </div>
      </header>
      {loadError && <div className="activity-detail-error workspace-refresh-error" role="alert"><span>{snapshot ? "Не удалось обновить рабочее пространство: " : "Не удалось подключить Entropy: "}{loadError}</span><div className="workspace-refresh-actions"><button type="button" disabled={refreshing} aria-busy={refreshing} onClick={() => void refresh()}>{refreshing ? "Проверяю…" : "Повторить"}</button><button type="button" onClick={() => openHelp("connection")}>Справка</button></div></div>}
      {memoryView ? <LazyView><MemoryCenter initialWorkspace={workspace} initialEditSourceId={memoryEditSourceId} onBack={leaveMemory} /></LazyView> : tasksView ? <LazyView><TaskCenter tasks={tasks} conversations={allConversations} formatConversationTitle={conversationTitle} selectedTask={taskDetail?.task || null} selectedEvents={taskDetail?.events || []} selectedId={selectedTaskId} filter={taskFilter} loadError={taskLoadError} live={live} focusMode={taskFocusMode} onToggleFocus={() => setTaskFocusMode((current) => !current)} onFilter={setTaskFilter} onSelect={selectTaskInCenter} onRefresh={() => void refresh()} onBack={leaveTasks} onOpenConversation={openTaskConversation} onContinue={(task) => { setFollowUpTask(task); continueTaskConversation(task); }} /></LazyView> : applicationsView ? <LazyView><CareerApplications conversations={visibleConversations} onOpenConversation={openCareerConversation} onAnalyzeApplication={analyzeCareerApplication} applicationDraftRequest={applicationDraftRequest} onApplicationDraftConsumed={(requestId) => setApplicationDraftRequest((current) => current?.requestId === requestId ? null : current)} /></LazyView> : <>
      <section className="conversation" ref={conversationRef} onScroll={(event) => { const element = event.currentTarget; stickToBottomRef.current = element.scrollHeight - element.scrollTop - element.clientHeight < 88; }} tabIndex={0} aria-label="Сообщения диалога">
        {!snapshot && loadError ? <div className="welcome connection-error" role="alert"><h1>Entropy пока <span>недоступен.</span></h1><p className="welcome-copy">{loadError}</p><button className="retry-button" type="button" onClick={() => void refresh()}>Повторить подключение</button></div> : !hasMessages && !busy && (workspace === "career" ? <CareerWelcome onSelect={(prompt) => { updateDraft(prompt); inputRef.current?.focus(); }} onOpenTracker={openApplications} onEditProfile={openCareerProfile} onOpenMemory={openMemory} /> : newConversation ? <GeneralWelcome onSelect={(prompt) => void send(prompt)} /> : <div className="welcome"><p className="welcome-copy">Загружаю диалог…</p></div>)}
        <div className="messages" aria-live="polite">{transcript.map((message) => <Message key={message.id} message={message} />)}</div>
        {busy && <div className="thinking-indicator" role="status" aria-live="polite">{chatTurnProgressLabel(latestTurn)}</div>}
        {latestTurn?.status === "interrupted" && <div className="turn-recovery-notice" role="status"><div><b>Запрос прерван при перезапуске</b><span>Ответ не продолжится автоматически. Проверь запрос перед повторной отправкой.</span></div><button type="button" onClick={restoreInterruptedRequest}>Вернуть запрос в поле</button></div>}
        {activity && <TaskRun detail={activity} live={live} />}
        {activityDetailError && <div className="activity-detail-error" role="alert"><span>Подробности последней задачи не загрузились: {activityDetailError}</span><button type="button" disabled={refreshing} aria-busy={refreshing} onClick={() => void refresh()}>{refreshing ? "Обновляю…" : "Повторить"}</button></div>}
      </section>
      <div className="composer-wrap">{followUpTask?.conversation_id === conversationId && <div className="task-followup-banner"><span>Контекст задачи подключён: <b>{followUpTask.request}</b><small>План и результат будут переданы Entropy с твоим следующим сообщением.</small></span><button type="button" aria-label="Отключить контекст задачи" onClick={() => setFollowUpTask(null)}>×</button></div>}{applicationLinkError && pendingApplicationLinkRef.current?.conversationId === conversationId && <div className="task-followup-banner" role="alert"><span>{applicationLinkError}</span><button className="application-link-retry" type="button" disabled={applicationLinkSaving} onClick={retryApplicationConversationLink}>{applicationLinkSaving ? "Связываю…" : "Повторить"}</button></div>}{applicationLookupError?.conversationId === conversationId && <div className="task-followup-banner" role="alert"><span>{applicationLookupError.message}</span>{applicationLookupError.openTracker ? <button type="button" onClick={openApplications}>Открыть отклики</button> : <button type="button" onClick={() => void openApplicationsForConversation(applicationLookupError.conversationId)}>Повторить</button>}</div>}<form className="composer" onSubmit={(event) => { event.preventDefault(); void send(); }}><textarea ref={inputRef} rows={1} aria-label={workspace === "career" ? "Сообщение по вакансии" : "Сообщение Entropy"} maxLength={workspace === "career" ? 24000 : 8000} placeholder={workspace === "career" ? "Вставь описание вакансии или задай вопрос…" : "Напиши Entropy, что нужно сделать…"} value={draft} onChange={(event) => { updateDraft(event.target.value); event.currentTarget.style.height = "auto"; event.currentTarget.style.height = `${Math.min(event.currentTarget.scrollHeight, 170)}px`; }} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void send(); } }} /><div className="composer-footer"><div className="composer-hints"><span className="hint-icon">↵</span> для отправки <span className="hint-sep">·</span> <span className="small-lock">⌑</span> Файлы не меняются автоматически</div><div className="composer-actions">{workspace === "career" && conversationId && selectedConversation && !sending && transcript.some((message) => message.speaker === "Kars") && <button className="career-save-application" type="button" disabled={applicationLookupPending === conversationId} aria-busy={applicationLookupPending === conversationId} onClick={() => void openApplicationsForConversation(conversationId)}>{applicationLookupPending === conversationId ? "Проверяю…" : "＋ В отклики"}</button>}<button className="send-button" type="submit" disabled={!draft.trim() || sending}><span>{sending ? "Отправка…" : "Отправить"}</span><b>↑</b></button></div></div></form><div className="disclaimer"><span className="sparkle">✧</span>{live ? "Текст запроса и выбранные документы/память отправляются модели через API и расходуют usage. В поиске работы ей также передаются найденные фрагменты RAG. Модель не имеет прямого доступа к диску; файлы проекта автоматически не меняются." : "Демо-режим: ответы синтетические, модель и инструменты пока не подключены."}</div></div>
      </>}
    </main>

    {!tasksView && !memoryView && (
      <WorkspaceActivityPanel
        loadError={loadError}
        hasSnapshot={snapshot !== null}
        busy={busy}
        live={live}
        careerWorkspace={workspace === "career"}
        showCareerNextAction={workspace === "career" && !applicationsView}
        events={activityItems}
        systemEventCount={systemEvents.length}
        eventLoadState={systemEventsLoadState}
        tasks={tasks}
        onRetryEvents={() => {
          setSystemEventsLoadState("loading");
          setSystemEventsRetryKey((current) => current + 1);
        }}
        onOpenEvent={(event) => {
          if (event.taskId) openTasksCenter(event.taskId);
          else window.location.assign(event.eventId ? appHref(observabilityEventUrl(event.eventId)) : appHref("/argus#events"));
        }}
        onOpenComposer={openActivityComposer}
        onRefresh={() => void refresh()}
        onOpenTask={openTasksCenter}
        onOpenCareerTracker={openApplications}
        onOpenLocalAgent={() => openHelp("local-agent")}
      />
    )}
    {helpTopic && (
      <WorkspaceHelpDialog
        topic={helpTopic}
        loadError={loadError}
        snapshot={snapshot}
        live={live}
        refreshing={refreshing}
        onClose={closeHelp}
        onRefresh={() => void refresh()}
        onOpenMemory={() => { closeHelp(); openMemory(); }}
        onOpenCareer={() => { closeHelp(); void switchWorkspace("career"); }}
        onOpenTasks={() => { closeHelp(); openTasksCenter(); }}
        onOpenLocalAgent={() => openHelp("local-agent")}
      />
    )}
    <CareerApplicationMatchDialog
      choices={applicationMatchChoices}
      onSelect={openMatchedApplication}
      onOpenAll={() => showApplications(null)}
      onClose={() => setApplicationMatchChoices(null)}
    />
    {auth.enabled && <PasswordChangeDialog
      open={passwordChangeOpen}
      onClose={() => setPasswordChangeOpen(false)}
      onChange={auth.changePassword}
    />}
    {auth.enabled && auth.user?.is_admin && <UserManagementDialog
      open={userManagementOpen}
      onClose={() => setUserManagementOpen(false)}
    />}
    <span className="sr-only" aria-live="polite">{pollTick > 0 ? "Состояние обновлено" : ""}</span>
  </div>;
}

export default App;
