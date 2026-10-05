import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/**
 * "No tracked games" is a valid, expected outcome — not an error. This state is
 * deliberately calm: no destructive colour, no failure wording.
 *
 * `otherQueueGames` (contract §3) separates the two empty results a viewer
 * would otherwise read as "the site is broken": an account whose games are all
 * in modes Deep History does not track (Normals, Quickplay, URF...), and one
 * Riot returned no games for at all.
 */
export function NoRankedGames({
  otherQueueGames,
}: {
  otherQueueGames: boolean;
}) {
  if (otherQueueGames) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>No tracked game modes in this account&apos;s recent games</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm text-muted-foreground">
          <p>
            This account does have recent games, but none in a mode Deep
            History tracks: Ranked Solo/Duo, Ranked Flex, ARAM, ARAM Mayhem or
            Arena. Normals, Quickplay and rotating modes are not included.
          </p>
          <p>
            The account and the Riot ID are fine. There is simply nothing in
            those modes to analyse here yet.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>No match history found for this Riot ID</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm text-muted-foreground">
        <p>Riot returned no games at all for this account on any region.</p>
        <p>
          It is worth checking the Riot ID for a typo: a fresh account, or one
          that has never played a game, looks exactly like this.
        </p>
      </CardContent>
    </Card>
  );
}
