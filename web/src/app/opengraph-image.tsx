import { ImageResponse } from "next/og";

export const alt = "Laning Lab League of Legends statistics";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    <div
      style={{
        alignItems: "flex-start",
        background: "#0a0a0a",
        border: "2px solid #262626",
        color: "#fafafa",
        display: "flex",
        flexDirection: "column",
        height: "100%",
        justifyContent: "center",
        padding: "86px",
        width: "100%",
      }}
    >
      <div style={{ color: "#d4d4d4", display: "flex", fontSize: 28, letterSpacing: 2 }}>
        LEAGUE OF LEGENDS DATA
      </div>
      <div style={{ display: "flex", fontSize: 84, fontWeight: 700, marginTop: 24 }}>
        Laning Lab
      </div>
      <div style={{ color: "#a1a1a1", display: "flex", fontSize: 36, marginTop: 20 }}>
        Player history, tier lists, counters, builds and runes.
      </div>
    </div>,
    size
  );
}
