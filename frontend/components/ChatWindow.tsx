"use client";

import {
    Fragment,
    useCallback,
    useEffect,
    useLayoutEffect,
    useRef,
    useState,
} from "react";
import { supabase } from "@/lib/supabase";
import { useAuth } from "@/lib/auth";
import {
    Check,
    ChevronDown,
    ChevronLeft,
    ChevronRight,
    ChevronUp,
    Copy,
    FileDown,
    Globe2,
    ImageOff,
    LucideSend,
    RefreshCw,
    Search as SearchIcon,
    Server,
    TerminalSquare,
    TriangleAlert,
    X,
} from "lucide-react";
import type { Credential, InfrastructureContext } from "@/app/page";
import { HighlightedSnippet, type EvidenceSearchRow } from "./SearchView";

const SEARCH_DEBOUNCE_MS = 300;
const SEARCH_RESULT_LIMIT = 50;
const SEARCH_MIN_QUERY = 3;
const PAGE_SIZE = 50;
const POLL_INTERVAL_MS = 15000;
const REALTIME_FALLBACK_POLL_INTERVAL_MS = 60000;
const REALTIME_SUBSCRIBE_TIMEOUT_MS = 5000;
const EVIDENCE_CHANNEL = "evidence";
const EVIDENCE_EVENT = "insert";
const POLL_ENABLED = process.env.NEXT_PUBLIC_CHAT_POLL_ENABLED !== "false";
const SCROLL_TOP_THRESHOLD = 40;
const AUTO_SCROLL_BOTTOM_THRESHOLD = 120;
const THUMB_BUCKET = "evidence-thumbs";
const THUMB_URL_TTL_SECONDS = 86400;
const THUMB_CACHE_STORAGE_KEY = "prawn:thumb-cache:v1";
// Re-sign shortly before the signed URL expires instead of caching forever.
const THUMB_REFRESH_SAFETY_MS = 60_000;
const THUMB_FAILURE_RETRY_MS = 60_000;
// Long transcripts are collapsed by default; the label + affordance stay visible.
const MEDIA_TEXT_COLLAPSE_CHARS = 280;

// Palette avatar colours resolve from the active system theme.
const SENDER_PALETTE = [
    "var(--accent)",
    "var(--ink)",
    "var(--ink-faint)",
] as const;

interface ThumbCacheEntry {
    url: string | null;
    expiresAt: number;
}

interface GalleryItem {
    id: string;
    url: string | null;
    mediaType: string;
    label: string;
}

const useIsomorphicLayoutEffect =
    typeof window !== "undefined" ? useLayoutEffect : useEffect;

export default function ChatWindow({ credential }: { credential: Credential | null }) {
    const { session } = useAuth();
    const [messages, setMessages] = useState<ChatMessage[]>([]);
    const [isProfileExpanded, setIsProfileExpanded] = useState(true);
    const [loading, setLoading] = useState(false);
    const [authError, setAuthError] = useState<string | null>(null);
    const [searchQuery, setSearchQuery] = useState("");
    const [searchResults, setSearchResults] = useState<EvidenceSearchRow[]>([]);
    const [searchLoading, setSearchLoading] = useState(false);
    const [searchError, setSearchError] = useState<string | null>(null);
    const [searchHasSearched, setSearchHasSearched] = useState(false);
    const [retryToken, setRetryToken] = useState(0);
    const [loadingOlder, setLoadingOlder] = useState(false);
    const [olderError, setOlderError] = useState<string | null>(null);
    const [hasMore, setHasMore] = useState(true);
    const [galleryIndex, setGalleryIndex] = useState<number | null>(null);
    const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);
    const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
    const [copyFailureId, setCopyFailureId] = useState<string | null>(null);
    const [feedRefreshToken, setFeedRefreshToken] = useState(0);
    const [, setThumbTick] = useState(0);
    const copyResetTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const bottomRef = useRef<HTMLDivElement>(null);
    const listRef = useRef<HTMLDivElement>(null);
    const searchInputRef = useRef<HTMLInputElement>(null);
    const nextOffsetRef = useRef(0);
    const hasMoreRef = useRef(true);
    const loadingOlderRef = useRef(false);
    const loadingInitialRef = useRef(false);
    const pendingPrependScrollRef = useRef<number | null>(null);
    const lastNewestIdRef = useRef<string | null>(null);
    const thumbCacheRef = useRef<Map<string, ThumbCacheEntry>>(new Map());
    const credentialId = credential?.id;

    const trimmedQuery = searchQuery.trim();
    const searchActive = trimmedQuery.length >= SEARCH_MIN_QUERY;

    const clearSearch = useCallback(() => {
        setSearchQuery("");
        setSearchResults([]);
        setSearchLoading(false);
        setSearchError(null);
        setSearchHasSearched(false);
    }, []);

    useEffect(() => {
        thumbCacheRef.current = readThumbCache();
    }, []);

    useEffect(() => {
        clearSearch();
        setRetryToken(0);
        setGalleryIndex(null);
        setSelectedMessageId(null);
        setCopiedMessageId(null);
        setCopyFailureId(null);
    }, [credentialId, clearSearch]);

    useEffect(() => {
        return () => {
            if (copyResetTimerRef.current) clearTimeout(copyResetTimerRef.current);
        };
    }, []);

    const copyMessage = useCallback(async (messageId: string, content: string | null) => {
        if (copyResetTimerRef.current) clearTimeout(copyResetTimerRef.current);
        try {
            if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
                throw new Error("Clipboard API unavailable");
            }
            await navigator.clipboard.writeText(content ?? "");
            setCopiedMessageId(messageId);
            setCopyFailureId(null);
        } catch {
            setCopiedMessageId(null);
            setCopyFailureId(messageId);
        }
        copyResetTimerRef.current = setTimeout(() => {
            setCopiedMessageId(null);
            setCopyFailureId(null);
        }, 2000);
    }, []);

    const exportChat = useCallback(
        (format: "json" | "csv") => {
            const rows = messages.map(toExportRow);
            const baseName = credentialId ? credentialId.slice(0, 8) : "chat";
            if (format === "json") {
                downloadTextFile(
                    `${baseName}-chat.json`,
                    serializeChatJson(rows),
                    "application/json",
                );
            } else {
                downloadTextFile(`${baseName}-chat.csv`, serializeChatCsv(rows), "text/csv");
            }
        },
        [messages, credentialId],
    );

    useEffect(() => {
        if (!credentialId) return;

        let cancelled = false;
        loadingInitialRef.current = true;
        nextOffsetRef.current = 0;
        hasMoreRef.current = true;
        setHasMore(true);
        setOlderError(null);
        loadingOlderRef.current = false;
        setLoadingOlder(false);

        async function fetchNewestPage(isPolling: boolean) {
            if (!isPolling) {
                setLoading(true);
                setAuthError(null);
                setMessages([]);
                lastNewestIdRef.current = null;
            }

            // Gate: must be authenticated to read evidence
            if (!session) {
                setAuthError("Sign in required to view exfiltrated messages.");
                if (!isPolling) {
                    setLoading(false);
                    loadingInitialRef.current = false;
                }
                return;
            }

            // Authenticated query to evidence_redacted view (truncated + masked content).
            // Newest-first page; the render order is restored by mergeMessages().
            const { data, error } = await supabase
                .from("evidence_redacted")
                .select("*")
                .eq("credential_id", credentialId)
                .order("created_at", { ascending: false })
                .range(0, PAGE_SIZE - 1);

            if (cancelled) return;

            if (error) {
                // A failed poll is silent; a failed first page is explicit.
                if (isPolling) return;
                setAuthError(describeLoadError(error as QueryFailure));
                setLoading(false);
                loadingInitialRef.current = false;
                return;
            }

            const rows = (data as ChatMessage[] | null) ?? [];

            if (isPolling) {
                // Refresh only the newest page and merge by id so paginated
                // history is never clobbered.
                setMessages((previous) => mergeMessages(previous, rows));
                return;
            }

            setMessages(mergeMessages([], rows));
            nextOffsetRef.current = rows.length;
            const more = rows.length === PAGE_SIZE;
            hasMoreRef.current = more;
            setHasMore(more);
            setLoading(false);
            loadingInitialRef.current = false;
        }

        void fetchNewestPage(false);

        // Realtime is primary: a private broadcast on the evidence channel
        // refreshes the newest page. Polling remains the fallback so the feed
        // keeps advancing when Realtime is unavailable.
        let intervalId: ReturnType<typeof setInterval> | undefined;
        let handleVisibilityChange: (() => void) | undefined;
        let channel: ReturnType<typeof supabase.channel> | null = null;
        let subscribeTimeoutId: ReturnType<typeof setTimeout> | undefined;
        let pollingFallback = false;

        function startPolling(intervalMs: number) {
            if (intervalId) clearInterval(intervalId);
            intervalId = setInterval(() => {
                if (typeof document !== "undefined" && document.visibilityState === "hidden") {
                    return;
                }
                void fetchNewestPage(true);
            }, intervalMs);
        }

        function fallBackToPolling(reason: string) {
            if (cancelled || pollingFallback) return;
            pollingFallback = true;
            console.debug(
                `[ChatWindow] Realtime ${reason}; polling every ${POLL_INTERVAL_MS}ms`,
            );
            startPolling(POLL_INTERVAL_MS);
        }

        if (POLL_ENABLED) {
            startPolling(REALTIME_FALLBACK_POLL_INTERVAL_MS);

            handleVisibilityChange = () => {
                if (typeof document !== "undefined" && document.visibilityState === "visible") {
                    void fetchNewestPage(true);
                }
            };

            if (typeof document !== "undefined") {
                document.addEventListener("visibilitychange", handleVisibilityChange);
            }

            channel = supabase.channel(EVIDENCE_CHANNEL, { config: { private: true } });
            channel.on("broadcast", { event: EVIDENCE_EVENT }, (event) => {
                if (cancelled) return;
                if (String(event.payload?.credential_id) !== credentialId) return;
                void fetchNewestPage(true);
            });
            subscribeTimeoutId = setTimeout(() => {
                fallBackToPolling("subscription timed out");
            }, REALTIME_SUBSCRIBE_TIMEOUT_MS);
            channel.subscribe((status) => {
                if (cancelled) return;
                const state = String(status);
                if (state === "SUBSCRIBED") {
                    if (subscribeTimeoutId) clearTimeout(subscribeTimeoutId);
                    subscribeTimeoutId = undefined;
                    return;
                }
                if (state === "CHANNEL_ERROR" || state === "TIMED_OUT") {
                    fallBackToPolling(state.toLowerCase());
                }
            });
        }

        return () => {
            cancelled = true;
            if (subscribeTimeoutId) clearTimeout(subscribeTimeoutId);
            if (intervalId) clearInterval(intervalId);
            if (handleVisibilityChange && typeof document !== "undefined") {
                document.removeEventListener("visibilitychange", handleVisibilityChange);
            }
            if (channel) {
                void supabase.removeChannel(channel);
                channel = null;
            }
        };
    }, [credentialId, session, feedRefreshToken]);

    const loadOlderPage = useCallback(async () => {
        if (!credentialId || !session) return;
        if (loadingOlderRef.current || loadingInitialRef.current || !hasMoreRef.current) return;

        loadingOlderRef.current = true;
        setLoadingOlder(true);
        setOlderError(null);

        const offset = nextOffsetRef.current;
        const { data, error } = await supabase
            .from("evidence_redacted")
            .select("*")
            .eq("credential_id", credentialId)
            .order("created_at", { ascending: false })
            .range(offset, offset + PAGE_SIZE - 1);

        if (error) {
            setOlderError(`Failed to load older messages: ${error.message}`);
            setLoadingOlder(false);
            loadingOlderRef.current = false;
            return;
        }

        const rows = (data as ChatMessage[] | null) ?? [];
        nextOffsetRef.current = offset + rows.length;
        const more = rows.length === PAGE_SIZE;
        hasMoreRef.current = more;
        setHasMore(more);
        setLoadingOlder(false);
        loadingOlderRef.current = false;

        if (rows.length > 0) {
            const container = listRef.current;
            pendingPrependScrollRef.current = container ? container.scrollHeight : null;
            setMessages((previous) => mergeMessages(previous, rows));
        }
    }, [credentialId, session]);

    const handleScroll = useCallback(() => {
        if (searchActive) return;
        const container = listRef.current;
        if (!container || container.scrollTop > SCROLL_TOP_THRESHOLD) return;
        void loadOlderPage();
    }, [searchActive, loadOlderPage]);

    useEffect(() => {
        if (!searchActive || !credentialId) {
            setSearchResults([]);
            setSearchLoading(false);
            setSearchError(null);
            setSearchHasSearched(false);
            return;
        }

        let active = true;
        setSearchLoading(true);
        setSearchError(null);

        const timer = window.setTimeout(async () => {
            const { data, error } = await supabase.rpc("search_evidence", {
                q: trimmedQuery,
                credential_id: credentialId,
                lim: SEARCH_RESULT_LIMIT,
            });
            if (!active) return;
            if (error) {
                setSearchResults([]);
                setSearchError(`Search failed: ${error.message}`);
            } else {
                setSearchResults((data as EvidenceSearchRow[] | null) ?? []);
                setSearchError(null);
            }
            setSearchHasSearched(true);
            setSearchLoading(false);
        }, SEARCH_DEBOUNCE_MS);

        return () => {
            active = false;
            window.clearTimeout(timer);
        };
    }, [searchActive, trimmedQuery, credentialId, retryToken]);

    useEffect(() => {
        if (typeof document === "undefined") return;

        function isTypingTarget(target: HTMLElement | null): boolean {
            if (!target) return false;
            const tag = target.tagName;
            return (
                tag === "INPUT" ||
                tag === "TEXTAREA" ||
                tag === "SELECT" ||
                target.isContentEditable
            );
        }

        function handleKeyDown(event: KeyboardEvent) {
            if (event.metaKey || event.ctrlKey || event.altKey) return;
            const target = event.target as HTMLElement | null;

            if (event.key === "Escape") {
                if (searchActive) {
                    clearSearch();
                    return;
                }
                setSelectedMessageId(null);
                return;
            }

            if (isTypingTarget(target)) return;

            if (event.key === "/") {
                event.preventDefault();
                searchInputRef.current?.focus();
                return;
            }

            if (event.key !== "j" && event.key !== "k") return;
            if (galleryIndex !== null) return;

            const navigable = messages.filter((message) => message.content);
            if (navigable.length === 0) return;
            event.preventDefault();

            setSelectedMessageId((previous) => {
                const currentIndex = previous
                    ? navigable.findIndex((message) => message.id === previous)
                    : -1;
                const nextIndex =
                    event.key === "j"
                        ? Math.min(currentIndex + 1, navigable.length - 1)
                        : Math.max(currentIndex - 1, 0);
                return navigable[nextIndex].id;
            });
        }

        document.addEventListener("keydown", handleKeyDown);
        return () => document.removeEventListener("keydown", handleKeyDown);
    }, [searchActive, clearSearch, galleryIndex, messages]);

    useEffect(() => {
        if (!selectedMessageId) return;
        if (!messages.some((message) => message.id === selectedMessageId)) {
            setSelectedMessageId(null);
        }
    }, [messages, selectedMessageId]);

    useEffect(() => {
        if (!selectedMessageId || galleryIndex !== null) return;
        const container = listRef.current;
        if (!container) return;
        const node = Array.from(
            container.querySelectorAll<HTMLElement>("[data-message-id]"),
        ).find((element) => element.dataset.messageId === selectedMessageId);
        node?.scrollIntoView({ block: "nearest" });
    }, [selectedMessageId, galleryIndex, messages]);

    useEffect(() => {
        if (searchActive) return;
        const newestId = messages.length > 0 ? messages[messages.length - 1].id : null;
        if (!newestId || newestId === lastNewestIdRef.current) return;
        lastNewestIdRef.current = newestId;

        const container = listRef.current;
        const nearBottom =
            !container ||
            container.scrollHeight - container.scrollTop - container.clientHeight <
                AUTO_SCROLL_BOTTOM_THRESHOLD;
        if (nearBottom) bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages, searchActive]);

    useIsomorphicLayoutEffect(() => {
        const previousHeight = pendingPrependScrollRef.current;
        if (previousHeight === null) return;
        pendingPrependScrollRef.current = null;

        const container = listRef.current;
        if (!container) return;
        const delta = container.scrollHeight - previousHeight;
        if (delta > 0) container.scrollTop += delta;
    }, [messages]);

    useEffect(() => {
        if (!session || messages.length === 0) return;
        const now = Date.now();
        const missing = messages.filter((message) => {
            if (!message.file_meta?.thumb_path) return false;
            const cached = thumbCacheRef.current.get(message.id);
            return !cached || cached.expiresAt <= now;
        });
        if (missing.length === 0) return;

        let cancelled = false;

        void (async () => {
            const signed = await Promise.all(
                missing.map(async (message) => {
                    const path = message.file_meta?.thumb_path;
                    if (!path) return null;
                    try {
                        const { data, error } = await supabase.storage
                            .from(THUMB_BUCKET)
                            .createSignedUrl(path, THUMB_URL_TTL_SECONDS);
                        if (error || !data?.signedUrl) {
                            return {
                                id: message.id,
                                url: null,
                                expiresAt: Date.now() + THUMB_FAILURE_RETRY_MS,
                            };
                        }
                        return {
                            id: message.id,
                            url: data.signedUrl,
                            expiresAt:
                                Date.now() +
                                THUMB_URL_TTL_SECONDS * 1000 -
                                THUMB_REFRESH_SAFETY_MS,
                        };
                    } catch {
                        return {
                            id: message.id,
                            url: null,
                            expiresAt: Date.now() + THUMB_FAILURE_RETRY_MS,
                        };
                    }
                }),
            );

            if (cancelled) return;
            for (const entry of signed) {
                if (!entry) continue;
                const { id, ...cacheEntry } = entry;
                thumbCacheRef.current.set(id, cacheEntry);
            }
            writeThumbCache(thumbCacheRef.current);
            if (signed.some(Boolean)) setThumbTick((value) => value + 1);
        })();

        return () => {
            cancelled = true;
        };
    }, [messages, session]);

    useEffect(() => {
        if (galleryIndex === null) return;
        const count = messages.filter((message) => message.file_meta?.thumb_path).length;
        if (count === 0) {
            setGalleryIndex(null);
        } else if (galleryIndex >= count) {
            setGalleryIndex(count - 1);
        }
    }, [messages, galleryIndex]);

    if (!credential) {
        return (
            <div className="flex-1 flex items-center justify-center bg-slate-200 text-slate-600">
                Select a chat to view exfiltrated messages
            </div>
        );
    }

    if (authError) {
        return (
            <div className="flex-1 flex items-center justify-center bg-slate-200 text-slate-600">
                <div className="text-center">
                    <p className="text-red-600 mb-2">{authError}</p>
                    <a href="/signin" className="text-accent hover:underline">
                        Sign in
                    </a>
                </div>
            </div>
        );
    }

    if (loading) {
        return (
            <div
                data-testid="chat-skeleton"
                aria-busy="true"
                aria-label="Loading messages"
                className="flex-1 overflow-hidden bg-paper p-4"
            >
                <span className="sr-only">Loading messages…</span>
                <div className="space-y-3">
                    {Array.from({ length: 6 }, (_, index) => (
                        <div
                            key={index}
                            className="flex animate-pulse items-start gap-2 motion-reduce:animate-none"
                        >
                            <div className="mt-0.5 h-8 w-8 shrink-0 rounded-full bg-slate-300" />
                            <div className="min-w-0 flex-1 space-y-2 rounded-lg bg-white/80 p-3 shadow-sm">
                                <div className="h-2.5 w-24 rounded bg-slate-300" />
                                <div className="h-2.5 w-full rounded bg-slate-200" />
                                <div className="h-2.5 w-2/3 rounded bg-slate-200" />
                            </div>
                        </div>
                    ))}
                </div>
            </div>
        );
    }

    const displayName = credential.meta?.bot_username
        ? `@${credential.meta.bot_username}`
        : credential.chat_name || credential.meta?.chat_title || "Unknown Bot";
    const chatName = credential.chat_name || credential.meta?.chat_title;
    const gatewayTelemetry = credential.meta?.gateway_telemetry;
    const infrastructureContext = credential.meta?.infrastructure_context;
    const commands = (gatewayTelemetry?.command_dictionary || [])
        .map((item) => item.command)
        .filter((command): command is string => Boolean(command));
    const infrastructureEndpoints = collectInfrastructureEndpoints(infrastructureContext);
    const hasEndpointProfile = Boolean(
        gatewayTelemetry?.configured_webhook_url ||
        gatewayTelemetry?.resolved_ip_address ||
        commands.length > 0 ||
        infrastructureEndpoints.length > 0
    );

    const searchSummary = searchLoading
        ? "Searching this chat…"
        : searchError
            ? "Search error"
            : searchActive && searchHasSearched
                ? `${searchResults.length} ${searchResults.length === 1 ? "match" : "matches"} in this chat`
                : searchActive
                    ? "Searching this chat…"
                    : trimmedQuery
                        ? "Type at least 3 characters to search this chat."
                        : "Press / to search this chat.";

    const galleryItems: GalleryItem[] = messages
        .filter((message) => Boolean(message.file_meta?.thumb_path))
        .map((message) => ({
            id: message.id,
            url: cachedThumbUrl(thumbCacheRef.current, message.id),
            mediaType: message.media_type || "media",
            label: displayNameFor(message),
        }));
    const galleryItem = galleryIndex === null ? undefined : galleryItems[galleryIndex];
    const textMessages = messages.filter((message) => message.content);
    const openGallery = (messageId: string) => {
        const index = galleryItems.findIndex((item) => item.id === messageId);
        if (index >= 0) setGalleryIndex(index);
    };

    return (
        <div className="flex-1 flex flex-col h-full bg-paper">
            <div className="border-b border-slate-200 bg-white">
                <div className="p-3 flex items-center gap-3">
                    <div className="flex flex-col min-w-0">
                        <span className="font-semibold text-slate-800 truncate">{displayName}</span>
                        <div className="flex items-center gap-2 mt-0.5">
                            <span className="bg-slate-200 px-1.5 py-0.5 rounded text-xs uppercase font-mono text-slate-600">
                                {credential.source}
                            </span>
                            <span className="text-xs font-mono text-slate-400">
                                ID: {credential.meta?.bot_id || credential.id.slice(0, 8)}
                            </span>
                            {chatName && (
                                <span className="text-xs text-slate-500 truncate" title={chatName}>
                                    {chatTypeLabel(credential.chat_type)}: {chatName}
                                </span>
                            )}
                        </div>
                    </div>
                    <div
                        role="group"
                        aria-label="Export chat"
                        title="Exports the currently loaded messages only"
                        className="ml-auto flex shrink-0 items-center gap-1.5"
                    >
                        <span className="hidden font-mono text-xs font-semibold uppercase tracking-wide text-slate-500 sm:inline">
                            Export
                        </span>
                        <button
                            type="button"
                            onClick={() => exportChat("json")}
                            aria-label="Export chat as JSON"
                            className="flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                        >
                            <FileDown className="h-3 w-3" aria-hidden="true" /> JSON
                        </button>
                        <button
                            type="button"
                            onClick={() => exportChat("csv")}
                            aria-label="Export chat as CSV"
                            className="flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                        >
                            <FileDown className="h-3 w-3" aria-hidden="true" /> CSV
                        </button>
                    </div>
                </div>
                <form
                    role="search"
                    className="mx-3 mb-3"
                    onSubmit={(event) => event.preventDefault()}
                >
                    <div className="flex items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-2 shadow-sm focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/25">
                        <SearchIcon aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-400" />
                        <input
                            ref={searchInputRef}
                            type="search"
                            value={searchQuery}
                            onChange={(event) => setSearchQuery(event.target.value)}
                            aria-label="Search this chat"
                            aria-describedby="chat-search-summary"
                            placeholder="Search this chat…  (press / to focus)"
                            className="w-full bg-transparent text-sm text-slate-900 outline-none placeholder:text-slate-400"
                        />
                        <kbd className="hidden shrink-0 rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 font-mono text-xs text-slate-500 md:inline">
                            /
                        </kbd>
                        {searchQuery && (
                            <button
                                type="button"
                                onClick={clearSearch}
                                aria-label="Clear search"
                                className="flex shrink-0 items-center gap-1 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-bold text-slate-600 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                            >
                                <X className="h-3 w-3" aria-hidden="true" /> Clear
                            </button>
                        )}
                    </div>
                    <p
                        id="chat-search-summary"
                        role="status"
                        aria-live="polite"
                        className="mt-2 text-xs text-slate-600"
                    >
                        {searchSummary}
                    </p>
                </form>
                {hasEndpointProfile && (
                    <div className="mx-3 mb-3 rounded border border-white/60 bg-white/70 shadow-sm backdrop-blur-md">
                        <button
                            type="button"
                            onClick={() => setIsProfileExpanded((value) => !value)}
                            aria-expanded={isProfileExpanded}
                            className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left"
                        >
                            <span className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                                <Server className="h-4 w-4 text-accent" />
                                Endpoint Profile
                            </span>
                            {isProfileExpanded ? (
                                <ChevronUp className="h-4 w-4 text-slate-500" />
                            ) : (
                                <ChevronDown className="h-4 w-4 text-slate-500" />
                            )}
                        </button>
                        {isProfileExpanded && (
                            <div className="px-3 pb-3 space-y-1 text-xs">
                                {gatewayTelemetry?.configured_webhook_url && (
                                    <div className="flex items-center gap-2">
                                        <Globe2 className="h-3 w-3 text-slate-400" />
                                        <span className="text-slate-600">Webhook:</span>
                                        <code className="font-mono text-accent truncate">
                                            {gatewayTelemetry.configured_webhook_url}
                                        </code>
                                    </div>
                                )}
                                {gatewayTelemetry?.resolved_ip_address && (
                                    <div className="flex items-center gap-2">
                                        <Server className="h-3 w-3 text-slate-400" />
                                        <span className="text-slate-600">IP:</span>
                                        <code className="font-mono text-accent">
                                            {gatewayTelemetry.resolved_ip_address}
                                        </code>
                                    </div>
                                )}
                                {commands.length > 0 && (
                                    <div className="flex items-start gap-2">
                                        <TerminalSquare className="h-3 w-3 text-slate-400 mt-0.5" />
                                        <span className="text-slate-600">Commands:</span>
                                        <div className="flex flex-wrap gap-1">
                                            {commands.slice(0, 20).map((cmd, i) => (
                                                <code
                                                    key={i}
                                                    className="px-1 rounded bg-slate-100 text-slate-700 font-mono"
                                                >
                                                    {cmd}
                                                </code>
                                            ))}
                                        </div>
                                    </div>
                                )}
                                {infrastructureEndpoints.length > 0 && (
                                    <div className="flex items-start gap-2">
                                        <LucideSend className="h-3 w-3 text-slate-400 mt-0.5" />
                                        <span className="text-slate-600">Endpoints:</span>
                                        <div className="flex flex-wrap gap-1">
                                            {infrastructureEndpoints.map((endpoint, i) => (
                                                <a
                                                    key={i}
                                                    href={endpoint}
                                                    target="_blank"
                                                    rel="noopener noreferrer"
                                                    className="px-1 rounded bg-slate-100 text-accent hover:underline font-mono text-xs"
                                                >
                                                    {endpoint}
                                                </a>
                                            ))}
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}
                    </div>
                )}
            </div>
            <div
                ref={listRef}
                role="log"
                aria-label="Message history"
                onScroll={handleScroll}
                className="flex-1 overflow-y-auto p-4 space-y-2"
                aria-busy={searchActive && searchLoading}
            >
                {searchActive ? (
                    <ChatSearchResults
                        loading={searchLoading}
                        error={searchError}
                        hasSearched={searchHasSearched}
                        results={searchResults}
                        query={trimmedQuery}
                        onRetry={() => setRetryToken((value) => value + 1)}
                        onClear={clearSearch}
                    />
                ) : (
                    <>
                        {olderError ? (
                            <div
                                role="alert"
                                className="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
                            >
                                <TriangleAlert aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                                <span className="min-w-0 flex-1">{olderError}</span>
                                <button
                                    type="button"
                                    onClick={() => void loadOlderPage()}
                                    className="flex items-center gap-1 rounded border border-red-300 bg-white px-2 py-1 font-bold text-red-800 hover:bg-red-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                                >
                                    <RefreshCw className="h-3 w-3" aria-hidden="true" /> Retry
                                </button>
                            </div>
                        ) : loadingOlder ? (
                            <div
                                role="status"
                                className="flex items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600"
                            >
                                <span
                                    aria-hidden="true"
                                    className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-300 border-t-accent motion-reduce:animate-none"
                                />
                                Loading earlier messages…
                            </div>
                        ) : !hasMore && messages.length > 0 ? (
                            <p className="py-1 text-center font-mono text-xs uppercase tracking-wide text-slate-500">
                                Beginning of history
                            </p>
                        ) : null}
                        {textMessages.length === 0 ? (
                            <div
                                data-testid="chat-empty"
                                className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center"
                            >
                                <h2 className="font-bold text-slate-900">
                                    {messages.length === 0
                                        ? "No messages captured yet"
                                        : "No text messages in this chat"}
                                </h2>
                                <p className="mt-1 text-sm text-slate-600">
                                    {messages.length === 0
                                        ? "This chat is connected but no evidence has been harvested. Wait for the next collector run, or refresh the feed."
                                        : "This conversation only contains media attachments right now."}
                                </p>
                                <button
                                    type="button"
                                    onClick={() => setFeedRefreshToken((value) => value + 1)}
                                    className="mt-3 flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent mx-auto"
                                >
                                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Refresh feed
                                </button>
                            </div>
                        ) : (
                            groupMessagesByDay(textMessages).map((group) => (
                            <Fragment key={group.key}>
                                <div
                                    role="separator"
                                    data-testid="day-separator"
                                    aria-label={group.label}
                                    className="sticky top-0 z-10 flex justify-center py-1"
                                >
                                    <span className="rounded-full bg-white/90 px-3 py-0.5 font-mono text-xs font-semibold uppercase tracking-wide text-slate-500 shadow-sm backdrop-blur">
                                        {group.label}
                                    </span>
                                </div>
                                {group.messages.map((message) => {
                                    const name = displayNameFor(message);
                                    const isSelected = selectedMessageId === message.id;
                                    const colorIndex = senderColorIndex(
                                        senderIdentityKey(message),
                                    );
                                    const thumbPath = message.file_meta?.thumb_path;
                                    const thumbUrl = thumbPath
                                        ? cachedThumbUrl(thumbCacheRef.current, message.id)
                                        : null;
                                    const transcriptText = mediaTextValue(
                                        message.file_meta?.transcript_text,
                                    );
                                    const ocrText = mediaTextValue(
                                        message.file_meta?.ocr_text,
                                    );
                                    const timestamp = new Date(message.created_at).toLocaleString();
                                    return (
                                        <div
                                            key={message.id}
                                            data-message-id={message.id}
                                            data-selected={isSelected ? "true" : undefined}
                                            aria-selected={isSelected}
                                            tabIndex={-1}
                                            className={`group flex items-start gap-2 rounded-lg transition-shadow ${
                                                isSelected
                                                    ? "ring-2 ring-accent ring-offset-2 ring-offset-paper"
                                                    : ""
                                            }`}
                                        >
                                            <span
                                                role="img"
                                                aria-label={name}
                                                title={name}
                                                data-testid="sender-avatar"
                                                data-color={String(colorIndex)}
                                                style={{ backgroundColor: SENDER_PALETTE[colorIndex] }}
                                                className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white"
                                            >
                                                {senderInitials(name)}
                                            </span>
                                            <div className="min-w-0 flex-1 bg-white rounded-lg p-2 shadow-sm">
                                                <div className="mb-1 flex items-center gap-2">
                                                    <span className="truncate text-xs font-semibold text-slate-800">
                                                        {name}
                                                    </span>
                                                    <button
                                                        type="button"
                                                        onClick={() =>
                                                            void copyMessage(message.id, message.content)
                                                        }
                                                        aria-label="Copy message"
                                                        className="flex shrink-0 items-center gap-1 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                                                    >
                                                        {copiedMessageId === message.id ? (
                                                            <Check className="h-3 w-3" aria-hidden="true" />
                                                        ) : (
                                                            <Copy className="h-3 w-3" aria-hidden="true" />
                                                        )}
                                                        <span>
                                                            {copiedMessageId === message.id
                                                                ? "Copied"
                                                                : copyFailureId === message.id
                                                                    ? "Copy failed"
                                                                    : "Copy"}
                                                        </span>
                                                    </button>
                                                    <time
                                                        dateTime={message.created_at}
                                                        title={timestamp}
                                                        tabIndex={0}
                                                        className="ml-auto whitespace-nowrap text-xs text-slate-400 opacity-100 transition-opacity focus:opacity-100 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
                                                    >
                                                        {timestamp}
                                                    </time>
                                                </div>
                                                <p className="text-sm text-slate-700 whitespace-pre-wrap">
                                                    {message.content}
                                                </p>
                                                {transcriptText && (
                                                    <DerivedMediaText
                                                        label="TRANSCRIPT"
                                                        text={transcriptText}
                                                    />
                                                )}
                                                {ocrText && (
                                                    <DerivedMediaText label="OCR" text={ocrText} />
                                                )}
                                                {thumbPath && (
                                                    <button
                                                        type="button"
                                                        onClick={() => openGallery(message.id)}
                                                        aria-label={`Open media preview for ${name}`}
                                                        className="mt-1 overflow-hidden rounded border border-slate-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                                                    >
                                                        {thumbUrl ? (
                                                            <img
                                                                src={thumbUrl}
                                                                alt={`${message.media_type || "media"} thumbnail from ${name}`}
                                                                loading="lazy"
                                                                decoding="async"
                                                                className="h-14 w-14 object-cover"
                                                            />
                                                        ) : (
                                                            <span
                                                                data-testid="thumb-placeholder"
                                                                className="flex h-14 w-14 flex-col items-center justify-center gap-0.5 bg-slate-100 text-xs uppercase tracking-wide text-slate-500"
                                                            >
                                                                <ImageOff
                                                                    aria-hidden="true"
                                                                    className="h-4 w-4"
                                                                />
                                                                <span>media</span>
                                                            </span>
                                                        )}
                                                    </button>
                                                )}
                                                {message.media_type && message.media_type !== "text" && (
                                                    <div className="mt-1 text-xs text-accent flex items-center gap-1">
                                                        <FileDown className="h-3 w-3" />
                                                        {message.media_type}
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    );
                                })}
                            </Fragment>
                            ))
                        )}
                        <div ref={bottomRef} />
                    </>
                )}
            </div>
            {galleryItem && galleryIndex !== null && (
                <MediaGallery
                    items={galleryItems}
                    index={galleryIndex}
                    onIndexChange={setGalleryIndex}
                    onClose={() => setGalleryIndex(null)}
                />
            )}
        </div>
    );
}

function MediaGallery({
    items,
    index,
    onIndexChange,
    onClose,
}: {
    items: GalleryItem[];
    index: number;
    onIndexChange: (index: number) => void;
    onClose: () => void;
}) {
    const dialogRef = useRef<HTMLDivElement>(null);
    const closeRef = useRef<HTMLButtonElement>(null);
    const indexRef = useRef(index);
    const itemsLengthRef = useRef(items.length);
    const onCloseRef = useRef(onClose);
    const onIndexChangeRef = useRef(onIndexChange);
    indexRef.current = index;
    itemsLengthRef.current = items.length;
    onCloseRef.current = onClose;
    onIndexChangeRef.current = onIndexChange;

    useEffect(() => {
        const previouslyFocused = document.activeElement as HTMLElement | null;
        closeRef.current?.focus();

        function handleKeyDown(event: KeyboardEvent) {
            const currentIndex = indexRef.current;
            const length = itemsLengthRef.current;
            if (event.key === "Escape") {
                event.preventDefault();
                onCloseRef.current();
                return;
            }
            if (event.key === "ArrowLeft") {
                if (currentIndex > 0) {
                    event.preventDefault();
                    onIndexChangeRef.current(currentIndex - 1);
                }
                return;
            }
            if (event.key === "ArrowRight") {
                if (currentIndex < length - 1) {
                    event.preventDefault();
                    onIndexChangeRef.current(currentIndex + 1);
                }
                return;
            }
            if (event.key !== "Tab") return;

            const dialog = dialogRef.current;
            if (!dialog) return;
            const focusable = Array.from(
                dialog.querySelectorAll<HTMLElement>(
                    'button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
                ),
            );
            if (focusable.length === 0) return;
            const first = focusable[0];
            const last = focusable[focusable.length - 1];
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }

        document.addEventListener("keydown", handleKeyDown);
        return () => {
            document.removeEventListener("keydown", handleKeyDown);
            previouslyFocused?.focus();
        };
    }, []);

    const item = items[index];
    if (!item) return null;

    return (
        <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
            onClick={(event) => {
                if (event.target === event.currentTarget) onClose();
            }}
        >
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-label="Media preview"
                className="w-full max-w-3xl rounded-xl bg-white p-4 text-slate-900 shadow-2xl"
            >
                <div className="mb-3 flex items-center gap-3">
                    <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold">{item.label}</p>
                        <p className="text-xs uppercase tracking-wide text-slate-400">
                            {item.mediaType} · {index + 1} of {items.length}
                        </p>
                    </div>
                    <button
                        ref={closeRef}
                        type="button"
                        onClick={onClose}
                        aria-label="Close media preview"
                        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-slate-500 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                        <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                </div>
                <div className="flex min-h-[50vh] items-center justify-center rounded-lg bg-slate-100">
                    {item.url ? (
                        <img
                            src={item.url}
                            alt={`${item.mediaType} from ${item.label}`}
                            className="max-h-[70vh] max-w-full object-contain"
                        />
                    ) : (
                        <span
                            data-testid="gallery-placeholder"
                            className="flex flex-col items-center gap-2 text-slate-400"
                        >
                            <ImageOff aria-hidden="true" className="h-10 w-10" />
                            <span className="text-sm">media</span>
                        </span>
                    )}
                </div>
                <div className="mt-3 flex items-center justify-between gap-3">
                    <button
                        type="button"
                        onClick={() => onIndexChange(index - 1)}
                        disabled={index === 0}
                        aria-label="Previous media"
                        className="flex items-center gap-1 rounded-md border border-slate-300 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                        <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" /> Previous
                    </button>
                    <button
                        type="button"
                        onClick={() => onIndexChange(index + 1)}
                        disabled={index >= items.length - 1}
                        aria-label="Next media"
                        className="flex items-center gap-1 rounded-md border border-slate-300 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                        Next <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                </div>
            </div>
        </div>
    );
}

function ChatSearchResults({
    loading,
    error,
    hasSearched,
    results,
    query,
    onRetry,
    onClear,
}: {
    loading: boolean;
    error: string | null;
    hasSearched: boolean;
    results: EvidenceSearchRow[];
    query: string;
    onRetry: () => void;
    onClear: () => void;
}) {
    if (loading) {
        return (
            <div
                role="status"
                className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600"
            >
                <span
                    aria-hidden="true"
                    className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-accent motion-reduce:animate-none"
                />
                Searching this chat…
            </div>
        );
    }

    if (error) {
        return (
            <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800"
            >
                <div className="flex flex-wrap items-center gap-3">
                    <TriangleAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
                    <span className="min-w-0 flex-1">{error}</span>
                    <button
                        type="button"
                        onClick={onRetry}
                        className="flex items-center gap-1.5 rounded-md border border-red-300 bg-white px-3 py-1.5 text-xs font-bold text-red-800 hover:bg-red-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Retry
                    </button>
                </div>
                <p className="mt-2 text-xs text-red-700">
                    Clear the search to return to the conversation.
                </p>
            </div>
        );
    }

    if (!hasSearched) {
        return null;
    }

    if (results.length === 0) {
        return (
            <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
                <h2 className="font-bold text-slate-900">No matches in this chat</h2>
                <p className="mt-1 text-sm text-slate-600">
                    No captured messages in this conversation match “{query}”.
                </p>
                <button
                    type="button"
                    onClick={onClear}
                    className="mt-3 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                    Back to the conversation
                </button>
            </div>
        );
    }

    return (
        <>
            {results.map((row) => {
                const senderKey = row.sender_key || "unknown";
                return (
                    <article
                        key={row.id}
                        className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm"
                    >
                        <div className="flex flex-wrap items-center gap-2">
                            <span
                                aria-hidden="true"
                                data-testid="sender-dot"
                                style={{
                                    backgroundColor: SENDER_PALETTE[senderColorIndex(senderKey)],
                                }}
                                className="h-2.5 w-2.5 shrink-0 rounded-full"
                            />
                            <span
                                title={senderKey}
                                className="rounded border border-accent/30 bg-accent/10 px-1.5 py-0.5 font-mono text-xs font-semibold text-accent-strong"
                            >
                                {senderKey}
                            </span>
                            {row.sender_pseudonym && row.sender_pseudonym !== senderKey && (
                                <span className="font-mono text-xs text-slate-400">
                                    {row.sender_pseudonym}
                                </span>
                            )}
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs uppercase tracking-wide text-slate-600">
                                {row.media_type || "text"}
                            </span>
                            <time
                                dateTime={row.created_at || undefined}
                                className="ml-auto whitespace-nowrap font-mono text-xs text-slate-500"
                            >
                                {row.created_at ? new Date(row.created_at).toLocaleString() : "Unknown time"}
                            </time>
                        </div>
                        <div className="mt-2">
                            <HighlightedSnippet snippet={row.snippet} />
                        </div>
                    </article>
                );
            })}
        </>
    );
}

function hashString(value: string): number {
    let hash = 0x811c9dc5;
    for (let index = 0; index < value.length; index += 1) {
        hash ^= value.charCodeAt(index);
        hash = Math.imul(hash, 0x01000193);
    }
    hash ^= hash >>> 16;
    hash = Math.imul(hash, 0x85ebca6b);
    hash ^= hash >>> 13;
    hash = Math.imul(hash, 0xc2b2ae35);
    hash ^= hash >>> 16;
    return hash >>> 0;
}

function senderIdentityKey(message: ChatMessage): string {
    return (
        message.sender_key ||
        message.sender_pseudonym ||
        message.sender_name ||
        "unknown"
    );
}

function displayNameFor(message: ChatMessage): string {
    if (message.sender_pseudonym) return message.sender_pseudonym;
    if (message.sender_name) return message.sender_name;
    if (message.sender_key) return message.sender_key.slice(-8);
    return "Unknown";
}

function senderColorIndex(key: string): number {
    return hashString(key) % SENDER_PALETTE.length;
}

function senderInitials(name: string): string {
    const trimmed = name.trim();
    const withoutPrefix = trimmed.replace(/^user[_:-]?/i, "");
    const words = withoutPrefix.split(/[\s._-]+/).filter(Boolean);
    if (words.length >= 2) {
        return `${words[0][0]}${words[1][0]}`.toUpperCase();
    }
    const compact = withoutPrefix.replace(/[^a-zA-Z0-9]/g, "");
    if (compact.length >= 2) return compact.slice(0, 2).toUpperCase();
    return (compact || trimmed || "?").slice(0, 2).toUpperCase();
}

function localDayKey(date: Date): string {
    return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
}

function dayLabel(date: Date, now: Date): string {
    if (localDayKey(date) === localDayKey(now)) return "Today";
    const yesterday = new Date(now);
    yesterday.setDate(now.getDate() - 1);
    if (localDayKey(date) === localDayKey(yesterday)) return "Yesterday";
    return date.toLocaleDateString(undefined, {
        year: "numeric",
        month: "long",
        day: "numeric",
    });
}

function groupMessagesByDay(
    messages: ChatMessage[],
): { key: string; label: string; messages: ChatMessage[] }[] {
    const groups: { key: string; label: string; messages: ChatMessage[] }[] = [];
    const now = new Date();
    for (const message of messages) {
        const date = new Date(message.created_at);
        const key = localDayKey(date);
        const last = groups[groups.length - 1];
        if (last && last.key === key) {
            last.messages.push(message);
        } else {
            groups.push({ key, label: dayLabel(date, now), messages: [message] });
        }
    }
    return groups;
}

function cachedThumbUrl(cache: Map<string, ThumbCacheEntry>, messageId: string): string | null {
    const entry = cache.get(messageId);
    if (!entry || !entry.url || entry.expiresAt <= Date.now()) return null;
    return entry.url;
}

function readThumbCache(): Map<string, ThumbCacheEntry> {
    const cache = new Map<string, ThumbCacheEntry>();
    try {
        const raw = window.sessionStorage.getItem(THUMB_CACHE_STORAGE_KEY);
        if (!raw) return cache;
        const now = Date.now();
        for (const [id, entry] of JSON.parse(raw) as [string, ThumbCacheEntry][]) {
            if (entry && entry.expiresAt > now) cache.set(id, entry);
        }
    } catch {
        // Storage can be unavailable or corrupt; start from an empty cache.
    }
    return cache;
}

function writeThumbCache(cache: Map<string, ThumbCacheEntry>) {
    try {
        const now = Date.now();
        const entries = [...cache.entries()].filter(([, entry]) => entry.expiresAt > now);
        window.sessionStorage.setItem(THUMB_CACHE_STORAGE_KEY, JSON.stringify(entries));
    } catch {
        // Storage can be unavailable; the in-memory cache still works.
    }
}

function mediaTextValue(value: unknown): string | null {
    return typeof value === "string" && value.trim() ? value.trim() : null;
}

function DerivedMediaText({ label, text }: { label: string; text: string }) {
    const [expanded, setExpanded] = useState(false);
    const isLong = text.length > MEDIA_TEXT_COLLAPSE_CHARS;
    const visible =
        isLong && !expanded
            ? `${text.slice(0, MEDIA_TEXT_COLLAPSE_CHARS).trimEnd()}…`
            : text;

    return (
        <div
            data-testid={`derived-media-text-${label.toLowerCase()}`}
            className="mt-1 rounded border border-slate-200 bg-slate-50 px-2 py-1.5"
        >
            <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs font-semibold uppercase tracking-wide text-slate-500">
                    {label}
                </span>
                {isLong && (
                    <button
                        type="button"
                        onClick={() => setExpanded((value) => !value)}
                        aria-expanded={expanded}
                        className="text-xs font-semibold text-accent-strong hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                        {expanded ? "Show less" : "Show more"}
                    </button>
                )}
            </div>
            <p className="mt-0.5 whitespace-pre-wrap text-xs text-slate-600">{visible}</p>
        </div>
    );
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

function collectInfrastructureEndpoints(context: InfrastructureContext | undefined): string[] {    if (!context) return [];
    const endpoints: string[] = [];
    if (context.api_urls && Array.isArray(context.api_urls)) {
        endpoints.push(...context.api_urls.filter((u): u is string => typeof u === 'string' && u.length > 0));
    }
    if (context.webhook_urls && Array.isArray(context.webhook_urls)) {
        endpoints.push(...context.webhook_urls.filter((u): u is string => typeof u === 'string' && u.length > 0));
    }
    return [...new Set(endpoints)];
}

interface QueryFailure {
    message: string;
    code?: string;
    status?: number;
}

function describeLoadError(error: QueryFailure): string {
    const isAuth =
        error.status === 401 ||
        error.status === 403 ||
        error.code === "PGRST301" ||
        error.code === "42501" ||
        /permission|denied|jwt|auth|rls/i.test(error.message);
    return isAuth
        ? "Sign in required to view exfiltrated messages."
        : `Failed to load messages: ${error.message}`;
}

function mergeMessages(current: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
    if (incoming.length === 0) return current;
    const byId = new Map<string, ChatMessage>();
    for (const message of current) byId.set(message.id, message);
    for (const message of incoming) byId.set(message.id, message);
    return Array.from(byId.values()).sort((left, right) => {
        const delta = new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
        return delta !== 0 ? delta : left.id.localeCompare(right.id);
    });
}

interface ChatFileMeta {
    thumb_path?: string | null;
    transcript_text?: string | null;
    ocr_text?: string | null;
    [key: string]: unknown;
}

interface ChatMessage {
    id: string;
    credential_id: string;
    sender_key?: string | null;
    sender_pseudonym: string | null;
    sender_name?: string | null;
    content: string | null;
    media_type: string | null;
    file_meta?: ChatFileMeta | null;
    is_broadcasted: boolean;
    created_at: string;
}

export interface ChatExportRow {
    id: string;
    created_at: string;
    sender: string;
    sender_key: string;
    sender_pseudonym: string;
    media_type: string;
    content: string;
}

const CSV_HEADER = ["id", "created_at", "sender", "media_type", "content"] as const;

function toExportRow(message: ChatMessage): ChatExportRow {
    return {
        id: message.id,
        created_at: message.created_at,
        sender: message.sender_pseudonym || message.sender_key || message.sender_name || "",
        sender_key: message.sender_key ?? "",
        sender_pseudonym: message.sender_pseudonym ?? "",
        media_type: message.media_type ?? "",
        content: message.content ?? "",
    };
}

/** RFC4180 field: always quoted, embedded quotes doubled. */
function csvField(value: string): string {
    return `"${value.replace(/"/g, '""')}"`;
}

export function serializeChatJson(rows: readonly ChatExportRow[]): string {
    return JSON.stringify(rows, null, 2);
}

/** Header row is always present; an empty chat yields a header-only file. */
export function serializeChatCsv(rows: readonly ChatExportRow[]): string {
    const lines = [CSV_HEADER.join(",")];
    for (const row of rows) {
        lines.push(
            [row.id, row.created_at, row.sender, row.media_type, row.content]
                .map(csvField)
                .join(","),
        );
    }
    return lines.join("\r\n");
}

function downloadTextFile(filename: string, contents: string, mimeType: string) {
    if (typeof document === "undefined") return;
    const blob = new Blob([contents], { type: `${mimeType};charset=utf-8` });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.rel = "noopener";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    // Revoke on the next tick so the download has started.
    setTimeout(() => {
        if (typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(url);
    }, 0);
}
