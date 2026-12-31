(() => {
  const host = document.createElement("div");
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
  <style>
    :host{all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647;font:14px/1.4 system-ui,sans-serif;
      --bg:#fff;--ink:#17202a;--line:#cfd8e0;--go:#0b6e69}
    @media (prefers-color-scheme:dark){:host{--bg:#18222c;--ink:#edf2f5;--line:#3a4956;--go:#3bb5ac}}
    button,input{font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:6px 10px}
    button{cursor:pointer} .go{background:var(--go);border-color:var(--go);color:var(--bg);font-weight:600}
    button:disabled{opacity:.5;cursor:default}
    section{width:260px;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:8px;display:grid;gap:8px}
    section[hidden]{display:none} #toggle{float:right;color:var(--ink)} input[type=text],input[type=number]{width:100%;box-sizing:border-box}
    p{margin:0;overflow-wrap:anywhere}
  </style>
  <section hidden>
    <label>Username <input type="text" id="user"></label>
    <label><input type="checkbox" value="stories" checked> Stories</label>
    <label><input type="checkbox" value="posts" checked> Posts</label>
    <label><input type="checkbox" value="reels" checked> Reels</label>
    <label><input type="checkbox" value="covers" checked> Reel cover images</label>
    <label><input type="checkbox" value="highlights"> Highlights</label>
    <label>Items per type (0 means all) <input type="number" id="limit" min="0" value="20"></label>
    <p>For stories and highlights, open each one once before you press Download.</p>
    <button class="go" id="start">Download</button>
    <button id="stop" disabled>Stop</button>
    <p id="status" role="status"></p>
  </section>
  <button id="toggle">Save profile</button>`;
  const mount = () => document.body.append(host);
  document.body ? mount() : addEventListener("DOMContentLoaded", mount);

  const $ = s => root.querySelector(s);
  let stopped = false;

  $("#toggle").onclick = () => {
    const panel = $("section");
    panel.hidden = !panel.hidden;
    const first = location.pathname.split("/")[1];
    if (!["", "p", "reel", "reels", "explore", "stories", "direct"].includes(first)) $("#user").value = first;
  };
  $("#stop").onclick = () => { stopped = true; };

  const clean = s => String(s).replace(/[^\p{L}\p{N}._-]+/gu, "_").replace(/^\.+/, "") || "untitled";
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  // Grid data often lacks video or carousel URLs, so ask for the full item when needed.
  async function complete(item) {
    const missing = (item.media_type === 2 && !item.video_versions) || (item.media_type === 8 && !item.carousel_media);
    if (!missing) return item;
    await sleep(1500 + Math.random() * 1500);
    try {
      const res = await fetch(`/api/v1/media/${item.pk}/info/`, { headers: { "x-ig-app-id": "936619743392459" } });
      return res.ok ? (await res.json()).items[0] : null;
    } catch { return null; }
  }

  function files(item, coverOnly) {
    const parts = item.carousel_media || [item];
    return parts.flatMap((m, i) => {
      const isVideo = !coverOnly && m.media_type === 2;
      const url = isVideo ? m.video_versions?.[0]?.url : m.image_versions2?.candidates?.[0]?.url;
      const suffix = parts.length > 1 ? `_${i + 1}` : "";
      return url ? [{ url, name: `${item.code || item.pk}${suffix}.${isVideo ? "mp4" : "jpg"}` }] : [];
    });
  }

  async function scrollFor(name, type, limit) {
    let height = 0, still = 0;
    while (!stopped && still < 3 && Store.list(name, type).length < limit) {
      scrollTo(0, document.body.scrollHeight);
      await sleep(2000 + Math.random() * 1500);
      still = document.body.scrollHeight === height ? still + 1 : 0;
      height = document.body.scrollHeight;
      $("#status").textContent = `Found ${Store.list(name, type).length} ${type}`;
    }
  }

  async function openTab(path) {
    const link = document.querySelector(`a[href="${path}"]`);
    if (!link) return false;
    link.click();
    await sleep(2500);
    return true;
  }

  $("#start").onclick = async () => {
    const name = $("#user").value.trim().replace(/^@/, "");
    const picked = new Set([...root.querySelectorAll("input:checked")].map(c => c.value));
    const limit = Number($("#limit").value) || Infinity;
    if (!name || !picked.size) return void ($("#status").textContent = "Enter a username and pick at least one type.");
    stopped = false;
    $("#start").disabled = true; $("#stop").disabled = false;
    let saved = 0, missed = 0;

    async function save(folder, file) {
      const res = await chrome.runtime.sendMessage({ url: file.url, filename: `${clean(name)}/${folder}/${file.name}` });
      res.ok ? saved++ : missed++;
      $("#status").textContent = `Saved ${saved}, missed ${missed}`;
      await sleep(400);
    }

    try {
      Store.readEmbedded();
      if (picked.has("posts")) {
        if (!await openTab(`/${name}/`) && location.pathname !== `/${name}/`) throw new Error("Open the profile page first.");
        await scrollFor(name, "posts", limit);
      }
      if ((picked.has("reels") || picked.has("covers")) && !stopped) {
        if (await openTab(`/${name}/reels/`) || location.pathname === `/${name}/reels/`) await scrollFor(name, "reels", limit);
      }
      for (const type of ["stories", "highlights", "posts", "reels"]) {
        const wanted = picked.has(type) || (type === "reels" && picked.has("covers"));
        if (!wanted) continue;
        for (const found of Store.list(name, type).slice(0, limit)) {
          if (stopped) break;
          if (type === "reels" && picked.has("covers"))
            for (const f of files(found, true)) await save("reels", { ...f, name: f.name.replace(/\.jpg$/, "_cover.jpg") });
          if (!picked.has(type)) continue;
          const item = await complete(found);
          if (!item) { missed++; continue; }
          const folder = type === "highlights" ? `highlights/${clean(found.album)}` : type;
          for (const f of files(item)) await save(folder, f);
        }
      }
      $("#status").textContent = saved || missed
        ? `${stopped ? "Stopped" : "Done"}. Saved ${saved}, missed ${missed}.`
        : "Nothing captured. Reload the profile page, then try again.";
    } catch (e) {
      $("#status").textContent = e.message;
    } finally {
      $("#start").disabled = false; $("#stop").disabled = true;
    }
  };
})();
