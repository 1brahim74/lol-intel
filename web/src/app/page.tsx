import { MatchHistoryPage } from "@/components/deep-history/MatchHistoryPage";
import { HomeContent } from "@/components/home/HomeContent";
import { fetchChampionNames } from "@/lib/champions";
import { getServerTierList } from "@/lib/server-api";

// The guide content under the search box is rendered on the server, so the
// first HTML response carries real text and links rather than an empty form.
// Dynamic like /tier-list: a build-time render would bake in an empty list
// while the API is not running.
export const dynamic = "force-dynamic";

export default async function Home() {
  const [names, top, middle, jungle] = await Promise.all([
    fetchChampionNames(),
    getServerTierList("TOP", "ALL", "ALL"),
    getServerTierList("MIDDLE", "ALL", "ALL"),
    getServerTierList("JUNGLE", "ALL", "ALL"),
  ]);
  return (
    <MatchHistoryPage>
      <HomeContent names={names} top={top} middle={middle} jungle={jungle} />
    </MatchHistoryPage>
  );
}
