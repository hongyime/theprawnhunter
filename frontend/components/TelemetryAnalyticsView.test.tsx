import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockFrom = vi.hoisted(() => vi.fn());

vi.mock("@/lib/supabase", () => ({
    supabase: { from: mockFrom },
}));

import TelemetryAnalyticsView from "./TelemetryAnalyticsView";

type Indicator = {
    id: string;
    credential_id: string | null;
    indicator_type: "network_domain" | "canonical_url" | "wallet_address";
    indicator_value: string;
    first_seen_at: string | null;
};

const DOMAIN: Indicator = {
    id: "i-1",
    credential_id: "abcdef1234567890",
    indicator_type: "network_domain",
    indicator_value: "evil.example",
    first_seen_at: "2026-01-01T00:00:00Z",
};

const WALLET: Indicator = {
    id: "i-2",
    credential_id: "abcdef1234567890",
    indicator_type: "wallet_address",
    indicator_value: "bc1qwallet",
    first_seen_at: null,
};

function thenable<T>(result: T) {
    return {
        then: (resolve: (value: T) => unknown, reject: (reason: unknown) => unknown) =>
            Promise.resolve(result).then(resolve, reject),
    };
}

function recordsBuilder(result: unknown) {
    const builder: Record<string, unknown> = {};
    builder.select = vi.fn(() => builder);
    builder.order = vi.fn(() => builder);
    builder.limit = vi.fn(() => builder);
    builder.eq = vi.fn(() => builder);
    builder.then = (resolve: (value: unknown) => unknown, reject: (reason: unknown) => unknown) =>
        Promise.resolve(result).then(resolve, reject);
    return builder;
}

function countBuilder(counts: Record<string, number>) {
    let indicatorType = "";
    const builder: Record<string, unknown> = {};
    builder.eq = vi.fn((column: string, value: string) => {
        if (column === "indicator_type") indicatorType = value;
        return builder;
    });
    builder.then = (resolve: (value: unknown) => unknown, reject: (reason: unknown) => unknown) =>
        Promise.resolve({ count: counts[indicatorType] ?? 0, error: null }).then(resolve, reject);
    return builder;
}

function install(options: {
    records?: Indicator[];
    counts?: Record<string, number>;
    error?: { message: string } | null;
}) {
    mockFrom.mockImplementation(() => ({
        select: vi.fn((columns: string) => {
            if (columns === "*") {
                return recordsBuilder({ data: options.records ?? [], error: options.error ?? null });
            }
            return countBuilder(options.counts ?? {});
        }),
    }));
}

beforeEach(() => {
    mockFrom.mockReset();
});

describe("TelemetryAnalyticsView", () => {
    it("prompts for a bot when credential scope has no credential", () => {
        render(<TelemetryAnalyticsView scope="credential" />);

        expect(screen.getByText("No bot selected")).toBeInTheDocument();
        expect(mockFrom).not.toHaveBeenCalled();
    });

    it("renders indicator rows and type counts for global scope", async () => {
        install({
            records: [DOMAIN, WALLET],
            counts: { network_domain: 3, canonical_url: 1, wallet_address: 2 },
        });

        render(<TelemetryAnalyticsView scope="global" />);

        expect(await screen.findByText("evil.example")).toBeInTheDocument();
        expect(screen.getByText("bc1qwallet")).toBeInTheDocument();
        expect(screen.getAllByText("Network Domain").length).toBeGreaterThan(0);
        expect(screen.getAllByText("Blockchain Wallet").length).toBeGreaterThan(0);
    });

    it("filters rows by indicator type", async () => {
        const user = userEvent.setup();
        install({ records: [DOMAIN, WALLET], counts: {} });

        render(<TelemetryAnalyticsView scope="global" />);
        await screen.findByText("evil.example");

        await user.click(screen.getByRole("button", { name: "Blockchain Wallet" }));

        expect(screen.queryByText("evil.example")).not.toBeInTheDocument();
        expect(screen.getByText("bc1qwallet")).toBeInTheDocument();
    });

    it("filters rows by search query", async () => {
        const user = userEvent.setup();
        install({ records: [DOMAIN, WALLET], counts: {} });

        render(<TelemetryAnalyticsView scope="global" />);
        await screen.findByText("evil.example");

        await user.type(screen.getByPlaceholderText("Search indicator values"), "evil");

        expect(screen.getByText("evil.example")).toBeInTheDocument();
        expect(screen.queryByText("bc1qwallet")).not.toBeInTheDocument();
    });

    it("shows the empty state when nothing matches", async () => {
        install({ records: [], counts: {} });

        render(<TelemetryAnalyticsView scope="global" />);

        expect(
            await screen.findByText("No indicators match the current filter.")
        ).toBeInTheDocument();
    });

    it("shows the fetch error", async () => {
        install({ records: [], error: { message: "telemetry unavailable" } });

        render(<TelemetryAnalyticsView scope="global" />);

        expect(await screen.findByText("telemetry unavailable")).toBeInTheDocument();
    });

    it("copies an indicator value to the clipboard", async () => {
        const user = userEvent.setup();
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.defineProperty(navigator, "clipboard", {
            configurable: true,
            value: { writeText },
        });
        install({ records: [DOMAIN], counts: {} });

        render(<TelemetryAnalyticsView scope="global" />);
        await screen.findByText("evil.example");

        await user.click(screen.getAllByLabelText("Copy indicator value")[0]);

        expect(writeText).toHaveBeenCalledWith("evil.example");
    });
});
