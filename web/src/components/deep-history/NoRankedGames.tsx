import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/**
 * "No ranked games" is a valid, expected outcome — not an error. This state is
 * deliberately calm: no destructive colour, no failure wording.
 */
export function NoRankedGames() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>No ranked games found for this Riot ID</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">
          This account has no ranked Solo/Duo games to show yet. Nothing is
          wrong — there is simply no history here.
        </p>
      </CardContent>
    </Card>
  );
}
