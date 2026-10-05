import championData from "@/data/champions.json";

const CDN = `https://ddragon.leagueoflegends.com/cdn/${championData.version}/img`;

export function itemIconUrl(itemId: number): string {
  return `${CDN}/item/${itemId}.png`;
}
