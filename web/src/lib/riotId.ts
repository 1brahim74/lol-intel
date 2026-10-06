/**
 * Client-side Riot ID validation.
 *
 * This is a mirror of the backend's rule set in `docs/API_CONTRACT.md` ("Riot ID
 * validation"), used only for fast UX feedback. The backend is authoritative,
 * and `account-v1` is the real authority on whether a name exists.
 *
 * The rules — and only these:
 *   - exactly one `#`
 *   - non-empty text on both sides after trimming whitespace
 *   - `tagLine` at most 5 characters
 *
 * Deliberately no character-class restrictions; inventing stricter rules would
 * reject Riot IDs the backend accepts.
 */

export type RiotIdValidationReason =
  | "missing_hash"
  | "empty_part"
  | "tag_too_long";

export type RiotIdValidation =
  | { ok: true; gameName: string; tagLine: string; normalized: string }
  | { ok: false; reason: RiotIdValidationReason };

export const RIOT_ID_REASON_MESSAGE: Record<RiotIdValidationReason, string> = {
  missing_hash: "Enter your Riot ID as gameName#tagLine.",
  empty_part: "Both the game name and the tag line are required.",
  tag_too_long: "The tag line can be at most 5 characters.",
};

export function validateRiotId(input: string): RiotIdValidation {
  // Copying a name from another site often carries invisible format characters
  // (zero-width spaces, direction marks). Riot IDs never contain them.
  const trimmed = input.replace(/\p{Cf}/gu, "").trim();

  const hashCount = (trimmed.match(/#/g) ?? []).length;
  if (hashCount !== 1) {
    return { ok: false, reason: "missing_hash" };
  }

  const [rawGameName, rawTagLine] = trimmed.split("#");
  const gameName = rawGameName.trim();
  const tagLine = rawTagLine.trim();

  if (gameName.length === 0 || tagLine.length === 0) {
    return { ok: false, reason: "empty_part" };
  }

  if (tagLine.length > 5) {
    return { ok: false, reason: "tag_too_long" };
  }

  return {
    ok: true,
    gameName,
    tagLine,
    normalized: `${gameName}#${tagLine}`,
  };
}
