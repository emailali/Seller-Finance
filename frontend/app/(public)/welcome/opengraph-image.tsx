import { ImageResponse } from "next/og";
import { formatAmount } from "@/lib/money";
import { BRAND } from "@/lib/navigation";
import { SAMPLE } from "@/lib/sample";

export const alt = "You sold 595.00. The bank got 328.50. Where did the rest go?";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function Image() {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between", padding: 72, background: "#0c0d0e", color: "#eceef0" }}>
        <div style={{ display: "flex", fontSize: 30, color: "#34d399" }}>{BRAND}</div>
        <div style={{ display: "flex", flexDirection: "column", fontSize: 76, lineHeight: 1.15, letterSpacing: -2 }}>
          <span>You sold {formatAmount(SAMPLE.gross_sales)}.</span>
          <span>The bank got {formatAmount(SAMPLE.stated_total)}.</span>
          <span style={{ color: "#9ba3ab" }}>Where did the rest go?</span>
        </div>
        <div style={{ display: "flex", fontSize: 26, color: "#9ba3ab" }}>Amazon.ae and Noon payouts, explained. Example with invented data.</div>
      </div>
    ),
    size,
  );
}
