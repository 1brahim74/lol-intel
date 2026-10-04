const KEY_PATTERN = /^[A-Za-z0-9-]{8,128}$/;

export async function GET(
  _request: Request,
  context: { params: Promise<{ file: string }> },
) {
  const { file } = await context.params;
  const key = process.env.INDEXNOW_KEY;

  // IndexNow requires the verification file at the origin root to authorize
  // every URL on the host. Static named routes still take precedence over this
  // single-segment fallback.
  if (!key || !KEY_PATTERN.test(key) || file !== `${key}.txt`) {
    return new Response("Not found\n", {
      status: 404,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }

  return new Response(`${key}\n`, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
