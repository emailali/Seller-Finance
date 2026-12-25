import { ImageResponse } from "next/og";
import { BRAND } from "@/lib/navigation";

export const OG_SIZE = { width: 1200, height: 630 };

/** The picture that messengers and social sites show for a guide. */
export function guideImage(heading: string) {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between", padding: 72, background: "#0c0d0e", color: "#eceef0" }}>
        <div style={{ display: "flex", fontSize: 30, color: "#34d399" }}>{BRAND}</div>
        <div style={{ display: "flex", fontSize: 68, lineHeight: 1.15, letterSpacing: -2 }}>{heading}</div>
        <div style={{ display: "flex", fontSize: 26, color: "#9ba3ab" }}>A guide for Amazon.ae and Noon sellers in the UAE</div>
      </div>
    ),
    OG_SIZE,
  );
}
