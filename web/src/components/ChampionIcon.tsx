import { championIconUrl, type ChampionNameMap } from "@/lib/champions";
import { cn } from "@/lib/utils";

/**
 * A champion's square portrait, always rendered beside its name.
 *
 * `alt` is deliberately empty: the name is right next to it in every caller, so
 * a described image would make a screen reader announce the champion twice.
 *
 * A plain <img> rather than next/image on purpose. These are 24-32px CDN icons;
 * routing them through Next's optimiser would proxy every portrait through the
 * droplet that also runs the crawler and the API, to save nothing. Riot's CDN
 * is already the right place to serve them from.
 *
 * When Data Dragon is unreachable the map is empty, so a same-sized muted box
 * stands in and the rows do not reflow.
 */
export function ChampionIcon({
  championId,
  champions,
  size = 24,
  className,
}: {
  championId: number;
  champions: ChampionNameMap;
  size?: number;
  className?: string;
}) {
  const src = championIconUrl(champions, championId);
  const shared = cn("shrink-0 rounded-sm bg-muted", className);

  if (!src) {
    return (
      <span
        aria-hidden="true"
        className={shared}
        style={{ width: size, height: size, display: "inline-block" }}
      />
    );
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element -- see note above
    <img
      src={src}
      alt=""
      width={size}
      height={size}
      loading="lazy"
      decoding="async"
      className={shared}
    />
  );
}
