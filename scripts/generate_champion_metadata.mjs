import { mkdir, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";

const versions = await fetch(
  "https://ddragon.leagueoflegends.com/api/versions.json"
).then((response) => response.json());
const version = versions[0];
if (typeof version !== "string") throw new Error("Data Dragon returned no version");

const payload = await fetch(
  `https://ddragon.leagueoflegends.com/cdn/${version}/data/en_US/champion.json`
).then((response) => response.json());
const champions = Object.fromEntries(
  Object.values(payload.data)
    .map((champion) => [
      Number(champion.key),
      {
        name: champion.name,
        image: champion.image?.full ?? `${champion.id}.png`,
      },
    ])
    .sort(([left], [right]) => left - right)
);

const output = resolve("web/src/data/champions.json");
await mkdir(dirname(output), { recursive: true });
await writeFile(output, `${JSON.stringify({ version, champions }, null, 2)}\n`);
console.log(`Wrote ${Object.keys(champions).length} champions from ${version}`);
