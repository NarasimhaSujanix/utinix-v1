import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import SourceText from "./SourceText";

describe("SourceText", () => {
  it("draws a cited table as a real table, not pipe text (Spark A, 24 Dec)", () => {
    const html = renderToStaticMarkup(
      <SourceText text={"Leave type | Regular staff |\n|---|---|\n| Earned Leave (EL) | Yes |"} />,
    );
    expect(html).toContain("<table");
    expect(html).toMatch(/<th[^>]*scope="col"[^>]*>Leave type<\/th>/);
    expect(html).toMatch(/<td[^>]*>Earned Leave \(EL\)<\/td>/);
    expect(html).not.toContain("|");
  });

  it("escapes markup in a passage instead of rendering it", () => {
    const html = renderToStaticMarkup(<SourceText text={"Clause <b>4.2</b> applies."} />);
    expect(html).toContain("&lt;b&gt;4.2&lt;/b&gt;");
  });
});
