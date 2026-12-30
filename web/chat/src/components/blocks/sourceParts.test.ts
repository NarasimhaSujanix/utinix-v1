import { describe, expect, it } from "vitest";
import { sourceParts } from "./sourceParts";

describe("sourceParts", () => {
  it("draws a cited markdown table as a table with its header (Spark A, 24 Dec)", () => {
    const quote = [
      "Leave type | Regular staff | Contract staff | Entitlement | Accumulation |",
      "|---|---|---|---|---|",
      "| Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days |",
      "| Casual Leave (CL) | Yes | Yes | 12 days a year | Not accumulated |",
    ].join("\n");
    expect(sourceParts(quote)).toEqual([
      {
        kind: "table",
        head: ["Leave type", "Regular staff", "Contract staff", "Entitlement", "Accumulation"],
        rows: [
          ["Earned Leave (EL)", "Yes", "No", "30 days a year", "Up to 300 days"],
          ["Casual Leave (CL)", "Yes", "Yes", "12 days a year", "Not accumulated"],
        ],
      },
    ]);
  });

  it("keeps a quote that starts mid-table as a headerless row", () => {
    expect(sourceParts("14 April 2026 | Maha Vishuba Sankranti / Dr B R Ambedkar Jayanti")).toEqual([
      { kind: "table", head: null, rows: [["14 April 2026", "Maha Vishuba Sankranti / Dr B R Ambedkar Jayanti"]] },
    ]);
  });

  it("splits clauses, bullets and steps", () => {
    const quote = "4.2 Energy charge:\n- First 50 units\n- Next 150 units\n\n1. Apply online\n2. Pay the fee";
    expect(sourceParts(quote)).toEqual([
      { kind: "paragraph", text: "4.2 Energy charge:" },
      { kind: "list", ordered: false, items: ["First 50 units", "Next 150 units"] },
      { kind: "list", ordered: true, items: ["Apply online", "Pay the fee"] },
    ]);
  });

  it("leaves plain prose and markup-looking text as text", () => {
    expect(sourceParts("Earned leave is not admissible to contract staff. <b>x</b>")).toEqual([
      { kind: "paragraph", text: "Earned leave is not admissible to contract staff. <b>x</b>" },
    ]);
  });
});
