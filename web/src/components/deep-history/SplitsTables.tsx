import { ChampionIcon } from "@/components/ChampionIcon";
import { InfoTooltip } from "@/components/InfoTooltip";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { ChampionBucket, HourBucket, RoleBucket } from "@/lib/api";
import { championName, type ChampionNameMap } from "@/lib/champions";
import { formatHour, roleLabel } from "@/lib/format";

import { WinRate } from "./WinRate";

function SampleSizeCell({ games, wins }: { games: number; wins: number }) {
  return (
    <TableCell className="tabular-nums">
      {games}
      <span className="text-muted-foreground"> / {wins}W</span>
    </TableCell>
  );
}

export function ChampionTable({
  buckets,
  championNames,
}: {
  buckets: ChampionBucket[];
  championNames: ChampionNameMap;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>By champion</CardTitle>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Champion</TableHead>
              <TableHead className="text-right">Games / wins</TableHead>
              <TableHead className="text-right">Win rate</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {buckets.map((bucket) => (
              <TableRow key={bucket.champion_id}>
                <TableCell className="font-medium">
                  <span className="flex items-center gap-2">
                    <ChampionIcon
                      championId={bucket.champion_id}
                      champions={championNames}
                    />
                    {championName(championNames, bucket.champion_id)}
                  </span>
                </TableCell>
                <SampleSizeCell games={bucket.games} wins={bucket.wins} />
                <TableCell className="text-right">
                  <WinRate winRate={bucket.win_rate} games={bucket.games} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export function RoleTable({ buckets }: { buckets: RoleBucket[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          By role
          <InfoTooltip label="About the roles shown">
            Deep History shows every role you played. ARAM, ARAM Mayhem and
            Arena have no roles, so those games appear as &ldquo;No role&rdquo;. The
            detailed laning report, coming in a later release, is limited to
            TOP and MIDDLE.
          </InfoTooltip>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Role</TableHead>
              <TableHead className="text-right">Games / wins</TableHead>
              <TableHead className="text-right">Win rate</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {buckets.map((bucket) => (
              <TableRow key={bucket.role}>
                <TableCell className="font-medium">
                  {roleLabel(bucket.role)}
                </TableCell>
                <SampleSizeCell games={bucket.games} wins={bucket.wins} />
                <TableCell className="text-right">
                  <WinRate winRate={bucket.win_rate} games={bucket.games} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export function HourTable({ buckets }: { buckets: HourBucket[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>By hour of day</CardTitle>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Local hour</TableHead>
              <TableHead className="text-right">Games / wins</TableHead>
              <TableHead className="text-right">Win rate</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {buckets.map((bucket) => (
              <TableRow key={bucket.hour}>
                <TableCell className="font-medium tabular-nums">
                  {formatHour(bucket.hour)}
                </TableCell>
                <SampleSizeCell games={bucket.games} wins={bucket.wins} />
                <TableCell className="text-right">
                  <WinRate winRate={bucket.win_rate} games={bucket.games} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
