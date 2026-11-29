import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ci, ColumnPicker, type ColumnInfo, usable } from "./AnalysisKit";

const cols: ColumnInfo[] = [
  { name: "sample_id", type: "text", unique: 1200 },
  { name: "soil_type", type: "text", unique: 3 },
  { name: "ph", type: "number", unique: 300 },
  { name: "date", type: "datetime" },
  { name: "crop", type: "text", unique: 6 },
];

describe("analysis helpers", () => {
  it("formats means with confidence intervals and missing values", () => {
    expect(ci({ n: 5, mean: 0.8543, std: 0.02, ci_low: 0.83, ci_high: 0.87, half_width: 0.0214 }, 3)).toBe("0.854 ± 0.021");
    expect(ci({ n: 1, mean: 2, std: 0, ci_low: null, ci_high: null, half_width: null }, 1)).toBe("2.0");
    expect(ci(undefined)).toBe("–");
  });

  it("mirrors the server's rule for usable input columns", () => {
    expect(cols.filter((c) => usable(c, 1200)).map((c) => c.name)).toEqual(["soil_type", "ph", "crop"]);
  });

  it("disables the target and unusable columns and selects all usable ones", () => {
    const onChange = vi.fn();
    render(<ColumnPicker columns={cols} rows={1200} selected={[]} onChange={onChange} disabled={["crop"]} />);
    expect((screen.getByRole("checkbox", { name: /sample_id/ }) as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("checkbox", { name: /crop/ }) as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("checkbox", { name: /soil_type/ }) as HTMLInputElement).disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    expect(onChange).toHaveBeenCalledWith(["soil_type", "ph"]);
  });
});
