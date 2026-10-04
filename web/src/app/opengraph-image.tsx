import { ImageResponse } from "next/og";

export const alt = "Laning Lab – evidence-based League of Legends statistics";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    <div
      style={{
        alignItems: "flex-start",
        background: "linear-gradient(135deg, #09090b 0%, #18181b 55%, #064e3b 140%)",
        color: "#fafafa",
        display: "flex",
        flexDirection: "column",
        height: "100%",
        justifyContent: "center",
        padding: "86px",
        width: "100%",
      }}
    >
      <div style={{ color: "#6ee7b7", display: "flex", fontSize: 28, letterSpacing: 3 }}>
        LEAGUE OF LEGENDS STATISTICS
      </div>
      <div style={{ display: "flex", fontSize: 84, fontWeight: 700, marginTop: 24 }}>
        Laning Lab
      </div>
      <div style={{ color: "#d4d4d8", display: "flex", fontSize: 36, marginTop: 20 }}>
        Tier lists, lane counters, builds and runes—with the evidence attached.
      </div>
    </div>,
    size
  );
}
