import championData from "@/data/champions.json";
import itemData from "@/data/items.json";

const CDN = `https://ddragon.leagueoflegends.com/cdn/${championData.version}/img`;

export function itemIconUrl(itemId: number): string {
  return `${CDN}/item/${itemId}.png`;
}

// Every Data Dragon item from every map, so items that exist only in ARAM,
// ARAM Mayhem, or Arena still read as a name instead of a bare id.
const ITEM_NAMES = itemData.items as Record<string, string>;

export function itemName(itemId: number): string {
  return ITEM_NAMES[String(itemId)] ?? `Item ${itemId}`;
}
