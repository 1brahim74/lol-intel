import { ImageResponse } from "next/og";

export const alt = "Laning Lab League of Legends statistics";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    <div
      style={{
        alignItems: "flex-start",
        background: "#0b0f14",
        border: "2px solid #27313d",
        color: "#f2f5f8",
        display: "flex",
        flexDirection: "column",
        height: "100%",
        justifyContent: "center",
        padding: "86px",
        width: "100%",
      }}
    >
      <div style={{ color: "#55b7a8", display: "flex", fontSize: 28, letterSpacing: 2 }}>
        LEAGUE OF LEGENDS DATA
      </div>
      <div style={{ display: "flex", fontSize: 84, fontWeight: 700, marginTop: 24 }}>
        Laning Lab
      </div>
      <div style={{ color: "#a8b2be", display: "flex", fontSize: 36, marginTop: 20 }}>
        Player history, tier lists, counters, builds and runes.
      </div>
    </div>,
    size
  );
}
