import { ImageResponse } from "next/og";

import { championIconUrl, championName, fetchChampionNames } from "@/lib/champions";
import { rankLabel } from "@/lib/format";
import { riotIdFromPathSegment } from "@/lib/riotId";
import { getServerPlayerCard } from "@/lib/server-api";

export const alt = "League of Legends player summary on Laning Lab";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

const TIER_COLOURS: Record<string, string> = {
  IRON: "#a8a29e",
  BRONZE: "#d6a27a",
  SILVER: "#cbd5e1",
  GOLD: "#facc15",
  PLATINUM: "#2dd4bf",
  EMERALD: "#34d399",
  DIAMOND: "#60a5fa",
  MASTER: "#e879f9",
  GRANDMASTER: "#f87171",
  CHALLENGER: "#fde68a",
};

/**
 * The picture Discord, X and chat apps show for a shared player link. It only
 * reads numbers the site already holds; an unknown or not-yet-looked-up player
 * gets a plain card with the name.
 */
export default async function PlayerImage({ params }: { params: Promise<{ id: string }> }) {
  const riotId = riotIdFromPathSegment((await params).id) ?? "Player";
  const [card, names] = await Promise.all([getServerPlayerCard(riotId), fetchChampionNames()]);
  const [gameName, tagLine] = riotId.split("#");
  const rate = card && card.games > 0 ? Math.round((card.wins / card.games) * 100) : null;

  return new ImageResponse(
    <div
      style={{
        background: "#0a0a0a",
        border: "2px solid #262626",
        color: "#fafafa",
        display: "flex",
        flexDirection: "column",
        height: "100%",
        justifyContent: "space-between",
        padding: "72px 80px",
        width: "100%",
      }}
    >
      <div style={{ color: "#a1a1a1", display: "flex", fontSize: 26, letterSpacing: 2 }}>LANING LAB · MATCH HISTORY</div>

      <div style={{ display: "flex", flexDirection: "column" }}>
        <div style={{ display: "flex", alignItems: "baseline", fontSize: 76, fontWeight: 700 }}>
          {gameName}
          <span style={{ color: "#737373", fontSize: 48, marginLeft: 12 }}>#{tagLine}</span>
        </div>
        {card?.solo_rank ? (
          <div style={{ color: TIER_COLOURS[card.solo_rank.tier] ?? "#fafafa", display: "flex", fontSize: 44, fontWeight: 600, marginTop: 12 }}>
            {rankLabel(card.solo_rank)}
          </div>
        ) : null}
      </div>

      {card && rate !== null ? (
        <div style={{ alignItems: "center", display: "flex", gap: 56 }}>
          <div style={{ display: "flex", flexDirection: "column" }}>
            <div style={{ color: rate >= 50 ? "#60a5fa" : "#f87171", display: "flex", fontSize: 56, fontWeight: 700 }}>{rate}%</div>
            <div style={{ color: "#a1a1a1", display: "flex", fontSize: 24 }}>
              {card.wins}W {card.losses}L · last {card.games}
            </div>
          </div>
          {card.kda !== null ? (
            <div style={{ display: "flex", flexDirection: "column" }}>
              <div style={{ display: "flex", fontSize: 56, fontWeight: 700 }}>{card.kda.toFixed(2)}</div>
              <div style={{ color: "#a1a1a1", display: "flex", fontSize: 24 }}>KDA</div>
            </div>
          ) : null}
          <div style={{ display: "flex", gap: 20, marginLeft: "auto" }}>
            {card.top_champions.map((champion) => {
              const icon = championIconUrl(names, champion.champion_id);
              return (
                <div key={champion.champion_id} style={{ alignItems: "center", display: "flex", flexDirection: "column", gap: 8 }}>
                  {icon ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={icon} width={96} height={96} alt={championName(names, champion.champion_id)} style={{ border: "2px solid #262626" }} />
                  ) : (
                    <div style={{ background: "#171717", display: "flex", height: 96, width: 96 }} />
                  )}
                  <div style={{ color: "#a1a1a1", display: "flex", fontSize: 20 }}>
                    {champion.games} · {Math.round((champion.wins / champion.games) * 100)}%
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <div style={{ color: "#a1a1a1", display: "flex", fontSize: 30 }}>Ranked history, champions, rank and LP on laning.gg</div>
      )}
    </div>,
    size
  );
}
