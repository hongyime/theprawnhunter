import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import NeoCard from "./NeoCard";

describe("NeoCard", () => {
    it("renders children with the shared semantic surface treatment", () => {
        render(<NeoCard>Body</NeoCard>);

        expect(screen.getByText("Body")).toHaveClass("neo-card");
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
