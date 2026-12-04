import { Card, CardContent, CardHeader } from "@/components/ui/card";

export type ChampionTips = {
  strengths: string[];
  weaknesses: string[];
  wants: string[];
  struggles: string[];
};

const TIP_SECTIONS = [
  ["strengths", "Strong at"],
  ["weaknesses", "Weak at"],
  ["wants", "Wants on the team"],
  ["struggles", "Struggles against"],
] as const;

/** The four hand-written tip cards shared by every champion page. */
export function ChampionTipsSection({ name, tips }: { name: string; tips: ChampionTips }) {
  return (
    <section aria-labelledby="champion-tips-heading" className="space-y-3">
      <h2 id="champion-tips-heading" className="text-2xl font-semibold">How {name} plays</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        {TIP_SECTIONS.map(([key, label]) => (
          <Card key={key}>
            <CardHeader>
              <h3 className="text-base font-semibold">{label}</h3>
            </CardHeader>
            <CardContent>
              <ul className="list-disc space-y-2 pl-5 text-sm leading-6">
                {tips[key].map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
    </section>
  );
}
