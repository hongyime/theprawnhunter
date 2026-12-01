import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import NeoCard from "./NeoCard";

describe("NeoCard", () => {
    it("renders children with the default neo styles", () => {
        render(<NeoCard>Body</NeoCard>);

        expect(screen.getByText("Body")).toHaveStyle({
            border: "2px solid var(--neo-border)",
            boxShadow: "4px 4px 0 var(--neo-shadow)",
            borderRadius: "0",
        });
    });

    it("passes className and merges style overrides", () => {
        render(
            <NeoCard className="custom" style={{ padding: "4px", boxShadow: "none" }}>
                Body
            </NeoCard>
        );

        const card = screen.getByText("Body");
        expect(card).toHaveClass("custom");
        expect(card).toHaveStyle({ padding: "4px", boxShadow: "none" });
    });
});
