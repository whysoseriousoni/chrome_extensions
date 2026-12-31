// Instagram's private web API: undocumented, so expect to patch this file when it changes.
const IG = (() => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const pause = () => sleep(1500 + Math.random() * 1500);

  async function call(path, body) {
    const csrf = document.cookie.match(/csrftoken=([^;]+)/)?.[1] || "";
    const res = await fetch(path, {
      method: body ? "POST" : "GET",
      credentials: "include",
      headers: { "x-ig-app-id": "936619743392459", "x-csrftoken": csrf },
      body: body && new URLSearchParams(body)
    });
    if (!res.ok) throw new Error(`Instagram returned ${res.status}. Wait a while, check you're logged in, then retry.`);
    return res.json();
  }

  async function profile(name) {
    const { data } = await call(`/api/v1/users/web_profile_info/?username=${encodeURIComponent(name)}`);
    if (!data?.user) throw new Error("Profile not found.");
    const u = data.user;
    const own = document.cookie.includes(`ds_user_id=${u.id}`);
    if (u.is_private && !u.followed_by_viewer && !own)
      throw new Error("This account is private and you don't follow it.");
    return u;
  }

  async function* posts(userId) {
    let cursor = "";
    do {
      const page = await call(`/api/v1/feed/user/${userId}/?count=33&max_id=${cursor}`);
      yield* page.items;
      cursor = page.more_available ? page.next_max_id : "";
      if (cursor) await pause();
    } while (cursor);
  }

  async function* reels(userId) {
    let cursor = "";
    do {
      const page = await call("/api/v1/clips/user/", { target_user_id: userId, page_size: 12, max_id: cursor });
      for (const { media } of page.items) {
        if (media.video_versions) { yield media; continue; }
        await pause(); // the list omits video URLs, so fetch the full item
        yield (await call(`/api/v1/media/${media.pk}/info/`)).items[0];
      }
      cursor = page.paging_info?.more_available ? page.paging_info.max_id : "";
      if (cursor) await pause();
    } while (cursor);
  }

  async function* highlights(userId) {
    const { tray } = await call(`/api/v1/highlights/${userId}/highlights_tray/`);
    for (const h of tray) {
      await pause();
      const data = await call(`/api/v1/feed/reels_media/?reel_ids=${encodeURIComponent(h.id)}`);
      for (const item of data.reels[h.id]?.items || []) yield { ...item, album: h.title };
    }
  }

  return { profile, posts, reels, highlights, sleep };
})();
