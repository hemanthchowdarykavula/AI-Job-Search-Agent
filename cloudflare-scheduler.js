export default {
  async scheduled(controller, env, ctx) {
    const now = new Date(controller.scheduledTime);
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      weekday: "short", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false
    }).formatToParts(now);
    const get = (t) => parts.find((p) => p.type === t)?.value;
    const weekday = get("weekday");
    const hour = Number(get("hour"));
    const minute = Number(get("minute"));
    const weekdays = new Set(["Mon","Tue","Wed","Thu","Fri"]);
    // Send exactly one dispatch per requested weekday slot. The cron is
    // 7,22,42 UTC minutes, so its first heartbeat is +7 or +12 minutes ET.
    // Later heartbeats previously cancelled queued GitHub production runs.
    const dueSlots = [[7,30],[10,0],[12,30],[15,30],[18,30],[21,0]];
    const localMinutes = hour * 60 + minute;
    const firstSlot = dueSlots.find(([slotHour, slotMinute]) => {
      const elapsed = localMinutes - (slotHour * 60 + slotMinute);
      return elapsed >= 0 && elapsed < 20;
    });

    if (!weekdays.has(weekday) || !firstSlot) return;
    const slot = get("year") + "-" + get("month") + "-" + get("day") +
      "T" + String(firstSlot[0]).padStart(2, "0") + ":" +
      String(firstSlot[1]).padStart(2, "0");

    const response = await fetch(
      "https://api.github.com/repos/hemanthchowdarykavula/AI-Job-Search-Agent/actions/workflows/daily-discovery.yml/dispatches",
      {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${env.GITHUB_DISPATCH_TOKEN}`,
          "Accept": "application/vnd.github+json",
          "X-GitHub-Api-Version": "2022-11-28",
          "User-Agent": "ai-job-search-cloudflare-scheduler"
        },
        body: JSON.stringify({ ref: "main", inputs: { force: "false", scheduled_slot: slot } })
      }
    );
    if (!response.ok) {
      throw new Error(`GitHub dispatch failed: ${response.status} ${await response.text()}`);
    }
  }
};
