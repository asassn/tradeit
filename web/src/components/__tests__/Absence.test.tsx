import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Provenance, Unresolved } from "../Absence";

describe("absence is content, not an error state", () => {
  it("states WHY a value is absent rather than leaving a blank", () => {
    // A blank reads as zero or not-applicable. The truth is usually more
    // useful: this company loses money.
    render(
      <Unresolved
        what="Price to earnings"
        reason="trailing twelve-month NetIncomeLoss is -228,125"
      />,
    );
    expect(screen.getByText(/not computed/)).toBeInTheDocument();
    expect(screen.getByText(/-228,125/)).toBeInTheDocument();
  });

  it("keeps the arithmetic present but folded, never truncated", () => {
    const lines = ["a = b / c", "d = e - f", "g = h + i"];
    render(<Provenance lines={lines} />);
    // Every line is in the DOM — a disclosure hides it from the eye, not
    // from the reader who opens it.
    for (const line of lines) {
      expect(screen.getByText(line)).toBeInTheDocument();
    }
    expect(screen.getByText("Show the working")).toBeInTheDocument();
  });

  it("renders nothing rather than an empty disclosure", () => {
    const { container } = render(<Provenance lines={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
