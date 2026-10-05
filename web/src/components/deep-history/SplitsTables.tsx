"use client";

import { useState } from "react";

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

import { ShowMoreButton } from "./ShowMoreButton";
import { WinRate } from "./WinRate";

// Long tables show their most useful rows and keep the rest behind a button.
const VISIBLE_CHAMPIONS = 10;
const VISIBLE_HOURS = 8;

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
  const [showAll, setShowAll] = useState(false);
  const visible = showAll ? buckets : buckets.slice(0, VISIBLE_CHAMPIONS);
  return (
    <Card>
      <CardHeader>
        <CardTitle>By champion</CardTitle>
        {buckets.length > VISIBLE_CHAMPIONS && !showAll ? (
          <p className="text-xs text-muted-foreground">Most played {VISIBLE_CHAMPIONS} of {buckets.length}</p>
        ) : null}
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
            {visible.map((bucket) => (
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
                  <WinRate winRate={bucket.win_rate} games={bucket.games} stacked />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <ShowMoreButton
          expanded={showAll}
          total={buckets.length}
          limit={VISIBLE_CHAMPIONS}
          noun="champions"
          onToggle={() => setShowAll((value) => !value)}
        />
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
            Deep History shows every role you played. ARAM and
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
                  <WinRate winRate={bucket.win_rate} games={bucket.games} stacked />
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
  const [showAll, setShowAll] = useState(false);
  // Collapsed, keep the busiest hours (the ones with real samples), still in
  // clock order so the table reads as a day.
  const visible = showAll
    ? buckets
    : [...buckets]
        .sort((a, b) => b.games - a.games || a.hour - b.hour)
        .slice(0, VISIBLE_HOURS)
        .sort((a, b) => a.hour - b.hour);
  return (
    <Card>
      <CardHeader>
        <CardTitle>By hour of day</CardTitle>
        {buckets.length > VISIBLE_HOURS && !showAll ? (
          <p className="text-xs text-muted-foreground">Busiest {VISIBLE_HOURS} of {buckets.length} hours</p>
        ) : null}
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
            {visible.map((bucket) => (
              <TableRow key={bucket.hour}>
                <TableCell className="font-medium tabular-nums">
                  {formatHour(bucket.hour)}
                </TableCell>
                <SampleSizeCell games={bucket.games} wins={bucket.wins} />
                <TableCell className="text-right">
                  <WinRate winRate={bucket.win_rate} games={bucket.games} stacked />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <ShowMoreButton
          expanded={showAll}
          total={buckets.length}
          limit={VISIBLE_HOURS}
          noun="hours"
          onToggle={() => setShowAll((value) => !value)}
        />
      </CardContent>
    </Card>
  );
}
