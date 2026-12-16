import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import NeoButton from "./NeoButton";

describe("NeoButton", () => {
    it("renders children and calls onClick", () => {
        const onClick = vi.fn();
        render(<NeoButton onClick={onClick}>Ping</NeoButton>);

        fireEvent.click(screen.getByRole("button", { name: "Ping" }));

        expect(onClick).toHaveBeenCalledTimes(1);
    });

    it("defaults to type=button and forwards disabled", () => {
        render(<NeoButton disabled>Ping</NeoButton>);

        const button = screen.getByRole("button", { name: "Ping" });
        expect(button).toHaveAttribute("type", "button");
        expect(button).toBeDisabled();
    });

    it("uses the shared semantic button treatment", () => {
        render(<NeoButton>Ping</NeoButton>);

        const button = screen.getByRole("button", { name: "Ping" });
        expect(button).toHaveClass("neo-button");
    });

    it("passes className and merges style overrides", () => {
        render(
            <NeoButton className="custom" style={{ padding: "1px" }}>
                Ping
            </NeoButton>
        );

        const button = screen.getByRole("button", { name: "Ping" });
        expect(button).toHaveClass("custom");
        expect(button).toHaveStyle({ padding: "1px" });
    });
});
