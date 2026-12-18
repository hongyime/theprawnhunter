"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { supabase } from "@/lib/supabase";
import {
    Activity,
    BarChart3,
    BellRing,
    ChevronLeft,
    ChevronRight,
    History,
    LayoutDashboard,
    ListChecks,
    LogOut,
    MessageSquareText,
    LucideTarget,
    Radar,
    Search,
} from "lucide-react";
import type { Credential, DashboardView } from "@/app/page";

export const TARGET_PAGE_SIZE = 500;
export const SEARCH_DEBOUNCE_MS = 250;
/** Below this length the sidebar filters the loaded rows in the browser. */
export const SERVER_SEARCH_MIN_QUERY = 2;
/** RPC result cap; the migration clamps this to 1..200 as well. */
export const SERVER_SEARCH_LIMIT = 200;

/** Single localStorage key that persists the rail's collapsed/expanded state. */
export const NAV_RAIL_STORAGE_KEY = "prawn-hunter:nav-rail";

export type SidebarCredential = Credential & { status?: string | null };

export const STATUS_FILTERS = ["active", "revoked", "pending", "unknown"] as const;
export const CHAT_TYPE_FILTERS = ["private", "group", "supergroup", "channel"] as const;

/** Views that carry the drill-down target browser beside the rail. */
export const TARGET_PANEL_VIEWS: readonly DashboardView[] = ["chat", "botTelemetry"];

export type TargetFilters = {
  query: string;
  statuses: readonly string[];
  chatTypes: readonly string[];
};

type NavItem = {
  view: DashboardView;
  label: string;
  icon: typeof ListChecks;
};

const NAV_ITEMS: readonly NavItem[] = [
  { view: "findings", label: "Findings", icon: ListChecks },
  { view: "search", label: "Search", icon: Search },
  { view: "watchlists", label: "Watchlists", icon: BellRing },
  { view: "watchlistHits", label: "Watchlist Hits", icon: History },
  { view: "chat", label: "Chat Feed", icon: MessageSquareText },
  { view: "botTelemetry", label: "Bot Intel", icon: Radar },
  { view: "globalTelemetry", label: "All Telemetry", icon: BarChart3 },
  { view: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { view: "ops", label: "Ops", icon: Activity },
];

export function showsTargetsPanel(view: DashboardView): boolean {
  return TARGET_PANEL_VIEWS.includes(view);
}

export function credentialStatus(cred: SidebarCredential): string {
  const status = (cred.status ?? "").toLowerCase();
  return status === "active" || status === "revoked" || status === "pending"
    ? status
    : "unknown";
}

/** Case-insensitive match against bot username, chat title and chat name. */
export function matchesTargetQuery(cred: SidebarCredential, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  const haystack = [cred.meta?.bot_username, cred.meta?.chat_title, cred.chat_name];
  return haystack.some(
    (value) => typeof value === "string" && value.toLowerCase().includes(needle),
  );
}

/** Keeps the first row per id so merged server/client results render once. */
export function dedupeTargetsById(
  targets: readonly SidebarCredential[],
): SidebarCredential[] {
  const seen = new Map<string, SidebarCredential>();
  for (const target of targets) {
    if (!seen.has(target.id)) seen.set(target.id, target);
  }
  return [...seen.values()];
}

/**
 * Text query AND status chips AND chat-type chips.
 * Chips within one group are OR'd; groups combine with AND.
 */
export function filterTargets(
  credentials: readonly SidebarCredential[],
  { query, statuses, chatTypes }: TargetFilters,
): SidebarCredential[] {
  return credentials.filter((cred) => {
    if (!matchesTargetQuery(cred, query)) return false;
    if (statuses.length > 0 && !statuses.includes(credentialStatus(cred))) return false;
    if (chatTypes.length > 0 && !chatTypes.includes((cred.chat_type ?? "").toLowerCase())) {
      return false;
    }
    return true;
  });
}

function ConfidenceBadge({ score }: { score: number | null }) {
  if (score === null || score === undefined) {
    return <span className="text-xs text-slate-400 font-mono">–</span>
  }
  const { label, cls } =
    score >= 0.8
      ? { label: 'High', cls: 'bg-accent/10 text-accent-strong' }
      : score >= 0.4
      ? { label: 'Med', cls: 'bg-slate-200 text-slate-700' }
      : { label: 'Low', cls: 'bg-red-100 text-red-800' }
  return (
    <span className={`text-xs px-1.5 py-0.5 rounded font-medium ${cls}`}>
      {label}
    </span>
  )
}

function chatTypeLabel(chatType?: string | null): string {
  switch (chatType) {
    case "private":
      return "DM";
    case "channel":
      return "Channel";
    case "group":
    case "supergroup":
      return "Group";
    default:
      return "Chat";
  }
}

type TargetsPanelProps = {
  credentials: readonly SidebarCredential[];
  sourceCredentials: readonly SidebarCredential[];
  filteredCredentials: readonly SidebarCredential[];
  loading: boolean;
  filtersActive: boolean;
  query: string;
  onQueryChange: (value: string) => void;
  filterInputRef: RefObject<HTMLInputElement | null>;
  activeStatuses: readonly string[];
  activeChatTypes: readonly string[];
  onToggleStatus: (status: string) => void;
  onToggleChatType: (chatType: string) => void;
  onClearFilters: () => void;
  serverSearchError: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  selected: Credential | null;
  onSelect: (cred: Credential) => void;
};

/**
 * The "Drill-down targets" browser. Rendered only for views that consume a
 * selected target (chat feed and Bot Intel); filter state lives in the parent
 * `Sidebar` so it survives the panel unmounting on other views.
 */
function TargetsPanel({
  credentials,
  sourceCredentials,
  filteredCredentials,
  loading,
  filtersActive,
  query,
  onQueryChange,
  filterInputRef,
  activeStatuses,
  activeChatTypes,
  onToggleStatus,
  onToggleChatType,
  onClearFilters,
  serverSearchError,
  hasMore,
  loadingMore,
  onLoadMore,
  selected,
  onSelect,
}: TargetsPanelProps) {
  return (
    <aside
      aria-label="Drill-down targets panel"
      className="flex min-w-0 flex-1 flex-col overflow-y-auto border-r bg-slate-50"
    >
      <div className="border-b bg-slate-100 px-4 py-2 font-mono text-xs font-bold uppercase tracking-[0.16em] text-slate-500">
        Drill-down targets
      </div>
      <div className="border-b bg-white p-3 space-y-2">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            ref={filterInputRef}
            type="search"
            aria-label="Search targets"
            placeholder="Search bot, chat title, chat name  (press /)"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            className="w-full rounded border border-slate-200 bg-slate-50 py-1.5 pl-7 pr-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none focus:ring-1 focus:ring-slate-400"
          />
        </div>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by status">
          {STATUS_FILTERS.map((status) => {
            const pressed = activeStatuses.includes(status);
            return (
              <button
                key={status}
                type="button"
                aria-pressed={pressed}
                onClick={() => onToggleStatus(status)}
                className={`rounded px-1.5 py-0.5 font-mono text-xs uppercase transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                  pressed
                    ? "bg-slate-800 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {status}
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by chat type">
          {CHAT_TYPE_FILTERS.map((chatType) => {
            const pressed = activeChatTypes.includes(chatType);
            return (
              <button
                key={chatType}
                type="button"
                aria-pressed={pressed}
                onClick={() => onToggleChatType(chatType)}
                className={`rounded px-1.5 py-0.5 font-mono text-xs uppercase transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                  pressed
                    ? "bg-accent text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {chatType}
              </button>
            );
          })}
        </div>
        <div
          role="status"
          aria-live="polite"
          className="font-mono text-xs uppercase tracking-[0.16em] text-slate-500"
        >
          {loading
            ? "Loading targets…"
            : `${filteredCredentials.length} of ${sourceCredentials.length} targets`}
        </div>
        {serverSearchError && (
          <p
            role="note"
            data-testid="server-search-note"
            className="rounded border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-700"
          >
            Server search unavailable — showing matches from loaded targets.
          </p>
        )}
      </div>
      <div
        role="list"
        aria-label="Drill-down targets"
        aria-busy={loading}
        className="flex flex-col"
      >
        {loading && (
          <div
            data-testid="targets-skeleton"
            aria-busy="true"
            aria-label="Loading targets"
            className="border-b p-4"
          >
            <div className="space-y-3">
              {Array.from({ length: 4 }, (_, index) => (
                <div
                  key={index}
                  className="animate-pulse space-y-2 motion-reduce:animate-none"
                >
                  <div className="h-3 w-2/3 rounded bg-slate-200" />
                  <div className="h-2.5 w-1/3 rounded bg-slate-100" />
                </div>
              ))}
            </div>
          </div>
        )}
        {!loading && filteredCredentials.length === 0 && (
          <div className="border-b p-4 text-sm text-slate-500">
            <p className="font-semibold text-slate-700">
              {credentials.length === 0 && !filtersActive
                ? "No targets found"
                : "No targets match"}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              {credentials.length === 0 && !filtersActive
                ? "Run a scan to discover exposed bots; new targets appear here automatically."
                : "Try a broader search or clear the active filters."}
            </p>
            {credentials.length > 0 && filtersActive && (
              <button
                type="button"
                onClick={onClearFilters}
                className="mt-2 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                Clear filters
              </button>
            )}
          </div>
        )}
        {filteredCredentials.map((cred) => (
          <div role="listitem" key={cred.id} className="contents">
            <button
              onClick={() => onSelect(cred)}
              className={`p-4 border-b text-left hover:bg-slate-100 transition-colors ${
                selected?.id === cred.id ? "bg-accent/10 border-l-4 border-l-accent" : ""
              }`}
            >
              <div className="flex justify-between w-full mb-1">
                <span className="font-semibold text-slate-800 truncate">
                  {cred.meta?.bot_username
                    ? `@${cred.meta.bot_username} / ${cred.meta.bot_id || '?'}`
                    : (cred.meta?.bot_id ? `@unknown / ${cred.meta.bot_id}` : (cred.meta?.chat_title || "Unknown Chat"))}
                </span>
                <span className="text-xs text-slate-400">
                  {new Date(cred.created_at).toLocaleDateString()}
                </span>
              </div>
              <div className="text-sm text-slate-500 truncate flex items-center gap-1">
                <span className="bg-slate-200 px-1 py-0.5 rounded text-xs uppercase font-mono">{cred.source}</span>
                <ConfidenceBadge score={cred.collection_yield_score ?? cred.confidence_score ?? null} />
                {typeof cred.chat_member_count === "number" && cred.chat_member_count > 1 && (
                  <span className="bg-slate-100 text-slate-600 px-1 py-0.5 rounded text-xs font-mono" title={`${cred.chat_member_count} members`}>
                    👥{cred.chat_member_count >= 1000 ? `${Math.round(cred.chat_member_count / 1000)}k` : cred.chat_member_count}
                  </span>
                )}
                <span className="font-mono text-xs opacity-70 truncate">ID: {cred.meta?.bot_id || cred.id.slice(0, 8)}</span>
              </div>
              {(cred.chat_name || cred.meta?.chat_title) && (
                <div className="text-xs text-slate-500 truncate mt-1">
                  <span className="bg-accent/10 text-accent-strong px-1 py-0.5 rounded-md font-mono" title={cred.chat_name || cred.meta?.chat_title}>
                    {chatTypeLabel(cred.chat_type)}: {cred.chat_name || cred.meta?.chat_title}
                  </span>
                </div>
              )}
            </button>
          </div>
        ))}
      </div>
      {hasMore && (
        <div className="border-b p-2">
          <button
            type="button"
            onClick={onLoadMore}
            disabled={loadingMore}
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50"
          >
            {loadingMore ? "Loading more…" : "Load more targets"}
          </button>
        </div>
      )}
    </aside>
  );
}

export default function Sidebar({
    selected,
    activeView,
    onViewChange,
    onSelect,
    onSignOut,
}: {
    selected: Credential | null;
    activeView: DashboardView;
    onViewChange: (view: DashboardView) => void;
    onSelect: (cred: Credential) => void;
    onSignOut: () => void;
}) {
    const [credentials, setCredentials] = useState<SidebarCredential[]>([]);
    const [loading, setLoading] = useState(true);
    const [hasMoreTargets, setHasMoreTargets] = useState(false);
    const [loadingMoreTargets, setLoadingMoreTargets] = useState(false);
    const [query, setQuery] = useState("");
    const [debouncedQuery, setDebouncedQuery] = useState("");
    const [activeStatuses, setActiveStatuses] = useState<string[]>([]);
    const [activeChatTypes, setActiveChatTypes] = useState<string[]>([]);
    const [serverTargets, setServerTargets] = useState<SidebarCredential[] | null>(null);
    const [serverSearchError, setServerSearchError] = useState<string | null>(null);
    const [railExpanded, setRailExpanded] = useState(false);
    const filterInputRef = useRef<HTMLInputElement>(null);

    // Restore the persisted rail state after mount so SSR stays collapsed.
    useEffect(() => {
        try {
            setRailExpanded(window.localStorage.getItem(NAV_RAIL_STORAGE_KEY) === "expanded");
        } catch {
            // Storage can be unavailable (private mode); fall back to collapsed.
        }
    }, []);

    function toggleRail() {
        setRailExpanded((current) => {
            const next = !current;
            try {
                window.localStorage.setItem(
                    NAV_RAIL_STORAGE_KEY,
                    next ? "expanded" : "collapsed",
                );
            } catch {
                // Ignore storage failures; the in-memory state still toggles.
            }
            return next;
        });
    }

    useEffect(() => {
        function handleKeyDown(event: KeyboardEvent) {
            if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
            const target = event.target as HTMLElement | null;
            const tag = target?.tagName;
            if (
                tag === "INPUT" ||
                tag === "TEXTAREA" ||
                tag === "SELECT" ||
                target?.isContentEditable
            ) {
                return;
            }
            event.preventDefault();
            filterInputRef.current?.focus();
        }

        document.addEventListener("keydown", handleKeyDown);
        return () => document.removeEventListener("keydown", handleKeyDown);
    }, []);

    useEffect(() => {
        const timer = setTimeout(() => setDebouncedQuery(query), SEARCH_DEBOUNCE_MS);
        return () => clearTimeout(timer);
    }, [query]);

    useEffect(() => {
        const trimmed = debouncedQuery.trim();
        if (trimmed.length < SERVER_SEARCH_MIN_QUERY) {
            setServerTargets(null);
            setServerSearchError(null);
            return;
        }

        let active = true;
        setServerSearchError(null);

        async function searchOnServer() {
            try {
                const { data, error } = await supabase.rpc("search_targets", {
                    q: trimmed,
                    lim: SERVER_SEARCH_LIMIT,
                });
                if (!active) return;
                if (error) {
                    setServerTargets(null);
                    setServerSearchError(error.message || "Server search failed");
                    return;
                }
                setServerTargets(
                    dedupeTargetsById(
                        Array.isArray(data) ? (data as SidebarCredential[]) : [],
                    ),
                );
            } catch (err) {
                if (!active) return;
                setServerTargets(null);
                setServerSearchError(
                    err instanceof Error ? err.message : "Server search failed",
                );
            }
        }

        searchOnServer();

        return () => {
            active = false;
        };
    }, [debouncedQuery]);

    const serverSearchActive = serverTargets !== null;
    const sourceCredentials = serverTargets ?? credentials;

    const filteredCredentials = useMemo(
        () =>
            filterTargets(sourceCredentials, {
                query: serverSearchActive ? "" : debouncedQuery,
                statuses: activeStatuses,
                chatTypes: activeChatTypes,
            }),
        [
            sourceCredentials,
            serverSearchActive,
            debouncedQuery,
            activeStatuses,
            activeChatTypes,
        ],
    );

    const filtersActive =
        debouncedQuery.trim().length > 0 ||
        activeStatuses.length > 0 ||
        activeChatTypes.length > 0;

    function toggleStatus(status: string) {
        setActiveStatuses((current) =>
            current.includes(status)
                ? current.filter((value) => value !== status)
                : [...current, status],
        );
    }

    function toggleChatType(chatType: string) {
        setActiveChatTypes((current) =>
            current.includes(chatType)
                ? current.filter((value) => value !== chatType)
                : [...current, chatType],
        );
    }

    function clearFilters() {
        setQuery("");
        setDebouncedQuery("");
        setActiveStatuses([]);
        setActiveChatTypes([]);
    }

    const fetchTargets = useCallback(async (offset: number) => {
        const append = offset > 0;
        if (append) setLoadingMoreTargets(true);
        console.log("[Sidebar] Fetching credentials...");

        try {
            // Fetch credentials via authenticated view
            let creds: SidebarCredential[] | null = null;
            let error: { message: string } | null = null;
            const pageEnd = offset + TARGET_PAGE_SIZE - 1;

            const { data: dataNew, error: errNew } = await supabase
                .from("discovered_credentials_public")
                .select("id, created_at, source, status, meta, confidence_score, collection_yield_score, chat_member_count, chat_id, chat_name, chat_type")
                .not("id", "is", null)
                // Prefer new collection_yield_score column when the view exposes it;
                // fall back to confidence_score for the legacy alias.
                .order("collection_yield_score", { ascending: false, nullsFirst: false })
                .order("created_at", { ascending: false })
                .order("id", { ascending: false })
                .range(offset, pageEnd);

            if (errNew && /confidence_score|collection_yield_score|chat_member_count|chat_name|chat_type|status/.test(errNew.message)) {
                // View is on old schema — migration 004 not applied yet.
                console.warn("[Sidebar] migration 004 not applied; falling back");
                const { data: dataOld, error: errOld } = await supabase
                    .from("discovered_credentials_public")
                    .select("id, created_at, source, meta")
                    .not("id", "is", null)
                    .order("created_at", { ascending: false })
                    .order("id", { ascending: false })
                    .range(offset, pageEnd);
                creds = dataOld;
                error = errOld;
            } else {
                creds = dataNew;
                error = errNew;
            }

            if (error) {
                console.error("[Sidebar] Error fetching credentials:", error.message);
                return;
            }

            const next = creds || [];

            console.log(`[Sidebar] Found ${next.length} bots with messages (sources: ${[...new Set(next.map(c => c.source))].join(', ') || 'none'})`);
            setCredentials((current) =>
                append ? dedupeTargetsById([...current, ...next]) : next,
            );
            setHasMoreTargets(next.length === TARGET_PAGE_SIZE);
        } catch (err) {
            console.error("[Sidebar] Exception fetching creds:", err);
        } finally {
            setLoading(false);
            setLoadingMoreTargets(false);
        }
    }, []);

    useEffect(() => {
        void fetchTargets(0);

        // NOTE: Raw realtime subscription removed.
        // After RLS hardening, anon cannot SELECT from exfiltrated_messages.
        // Authenticated users should use safe polling or refetch-on-focus instead.
        // Real-time updates require authenticated Supabase Realtime with RLS policies.
    }, [fetchTargets]);

    return (
        <div className="flex h-full bg-slate-50">
            <nav
                aria-label="Primary"
                className={`flex shrink-0 flex-col overflow-y-auto border-r bg-slate-50 transition-[width] duration-200 ${
                    railExpanded ? "w-52" : "w-14"
                }`}
            >
                <div className="border-b bg-white">
                    <div
                        className={`flex items-center px-2 py-2 ${
                            railExpanded ? "gap-2" : "justify-center"
                        }`}
                    >
                        <LucideTarget className="h-5 w-5 shrink-0 text-accent" aria-hidden="true" />
                        {railExpanded && (
                            <span className="truncate text-sm font-bold text-slate-800">
                                The Prawn Hunter
                            </span>
                        )}
                    </div>
                    <button
                        type="button"
                        onClick={toggleRail}
                        aria-label={railExpanded ? "Collapse navigation" : "Expand navigation"}
                        aria-expanded={railExpanded}
                        title={railExpanded ? "Collapse navigation" : "Expand navigation"}
                        className="flex w-full items-center justify-center gap-1 border-t py-1.5 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
                    >
                        {railExpanded ? (
                            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                        ) : (
                            <ChevronRight className="h-4 w-4" aria-hidden="true" />
                        )}
                        {railExpanded && (
                            <span className="text-xs font-semibold">Collapse</span>
                        )}
                    </button>
                </div>
                <div className="flex flex-col gap-1 p-2">
                    {NAV_ITEMS.map(({ view, label, icon: Icon }) => {
                        const active = activeView === view;
                        return (
                            <button
                                key={view}
                                type="button"
                                aria-label={label}
                                aria-pressed={active}
                                title={label}
                                onClick={() => onViewChange(view)}
                                className={`flex w-full items-center rounded-md border-l-[3px] py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                                    railExpanded ? "gap-2 px-2.5" : "justify-center px-0"
                                } ${
                                    active
                                        ? "border-l-accent bg-white text-slate-900 ring-1 ring-slate-200"
                                        : "border-l-transparent text-slate-500 hover:bg-slate-200 hover:text-slate-800"
                                }`}
                            >
                                <Icon className="h-5 w-5 shrink-0" aria-hidden="true" />
                                {railExpanded && <span className="truncate">{label}</span>}
                            </button>
                        );
                    })}
                </div>
                <div className="mt-auto border-t border-slate-200 p-2">
                    <button
                        type="button"
                        onClick={onSignOut}
                        aria-label="Sign Out"
                        title="Sign Out"
                        className={`flex w-full items-center rounded-md py-2 text-sm font-semibold text-slate-500 transition-colors hover:bg-slate-200 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                            railExpanded ? "gap-2 px-2.5" : "justify-center px-0"
                        }`}
                    >
                        <LogOut className="h-5 w-5 shrink-0" aria-hidden="true" />
                        {railExpanded && <span className="truncate">Sign Out</span>}
                    </button>
                </div>
            </nav>
            {showsTargetsPanel(activeView) && (
                <TargetsPanel
                    credentials={credentials}
                    sourceCredentials={sourceCredentials}
                    filteredCredentials={filteredCredentials}
                    loading={loading}
                    filtersActive={filtersActive}
                    query={query}
                    onQueryChange={setQuery}
                    filterInputRef={filterInputRef}
                    activeStatuses={activeStatuses}
                    activeChatTypes={activeChatTypes}
                    onToggleStatus={toggleStatus}
                    onToggleChatType={toggleChatType}
                    onClearFilters={clearFilters}
                    serverSearchError={serverSearchError}
                    hasMore={!serverSearchActive && hasMoreTargets}
                    loadingMore={loadingMoreTargets}
                    onLoadMore={() => void fetchTargets(credentials.length)}
                    selected={selected}
                    onSelect={onSelect}
                />
            )}
        </div>
    );
}
