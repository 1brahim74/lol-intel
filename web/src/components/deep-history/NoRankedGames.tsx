import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/**
 * "No ranked games" is a valid, expected outcome — not an error. This state is
 * deliberately calm: no destructive colour, no failure wording.
 *
 * `otherQueueGames` (contract §3) separates the two empty results a viewer
 * would otherwise read as "the site is broken": an account that has Normal,
 * ARAM or Flex games but nothing in Ranked Solo/Duo (the only queue Deep
 * History analyses), and one Riot returned no games for at all.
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
          <CardTitle>No Ranked Solo/Duo games on this account</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm text-muted-foreground">
          <p>
            This account does have games — Normal, ARAM or Flex — but Deep
            History only analyses Ranked Solo/Duo, because that is the queue
            every comparison in this project is built from.
          </p>
          <p>
            The account and the Riot ID are fine. There is simply no Ranked
            Solo/Duo history to analyse here.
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
