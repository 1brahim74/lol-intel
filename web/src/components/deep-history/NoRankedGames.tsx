import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/**
 * "No games" is a valid, expected outcome — not an error. This state is
 * deliberately calm: no destructive colour, no failure wording.
 *
 * Every game mode is collected, so `otherQueueGames` (contract §3) is now only
 * true when Riot reported games for the account but returned none to collect.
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
          <CardTitle>No games could be collected for this account</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm text-muted-foreground">
          <p>
            Riot knows this account has played, but returned no games we could
            read. This is usually temporary.
          </p>
          <p>
            The account and the Riot ID are fine. Try the lookup again in a
            minute.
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
