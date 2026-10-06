import championData from "@/data/champions.json";
import itemData from "@/data/items.json";
import runeData from "@/data/runes.json";
import spellData from "@/data/spells.json";

const CDN = `https://ddragon.leagueoflegends.com/cdn/${championData.version}/img`;

export function itemIconUrl(itemId: number): string {
  // Ids come from first-party integer columns; the guard keeps the CDN path a
  // plain number even if that ever changes.
  const id = Number.isInteger(itemId) ? itemId : 0;
  return `${CDN}/item/${id}.png`;
}

// Every Data Dragon item from every map, so items that exist only in ARAM
// or Arena still read as a name instead of a bare id.
const ITEM_NAMES = itemData.items as Record<string, string>;

export function itemName(itemId: number): string {
  return ITEM_NAMES[String(itemId)] ?? `Item ${itemId}`;
}

const SPELLS = spellData.items as Record<string, { name: string; image: string }>;
const RUNES = runeData.items as Record<string, { name: string; icon: string }>;

export interface GameIcon {
  url: string;
  name: string;
}

/** Summoner spell icon, or null for an id Data Dragon does not list. */
export function spellIcon(spellId: number): GameIcon | null {
  const spell = SPELLS[String(spellId)];
  return spell ? { url: `${CDN}/spell/${spell.image}`, name: spell.name } : null;
}

/** Rune icon (the first selection of a match's rune page is its keystone). */
export function runeIcon(runeId: number | undefined): GameIcon | null {
  const rune = runeId === undefined ? undefined : RUNES[String(runeId)];
  // Rune art is served from the version-less CDN root.
  return rune
    ? { url: `https://ddragon.leagueoflegends.com/cdn/img/${rune.icon}`, name: rune.name }
    : null;
}
