const Store = (() => {
  const media = new Map(); // pk -> item
  const ids = {};          // username -> user id

  function walk(node, ctx) {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) return node.forEach(n => walk(n, ctx));
    const uid = node.pk || node.id;
    if (node.username && uid) ids[node.username] = String(uid);
    if (String(node.id).startsWith("highlight:") && node.title)
      ctx = { ...ctx, album: node.title, owner: node.user?.pk || node.user?.id };
    else if (Array.isArray(node.items) && node.user)
      ctx = { ...ctx, owner: node.user.pk || node.user.id };
    if (node.pk && node.image_versions2) {
      const key = String(node.pk);
      const item = media.get(key) || {};
      for (const [k, v] of Object.entries(node)) if (v != null) item[k] = v;
      const owner = node.user?.pk || node.user?.id || node.owner?.id || ctx.owner;
      if (owner) item.ownerId = String(owner);
      if (ctx.album) item.album = ctx.album;
      if (ctx.reelsTab) item.fromReelsTab = true;
      media.set(key, item);
      return;
    }
    Object.values(node).forEach(n => walk(n, ctx));
  }

  function ingest(text, path = location.pathname) {
    const ctx = { reelsTab: /\/reels\/?$/.test(path) };
    const clean = text.replace(/^for \(;;\);/, "");
    let docs;
    try { docs = [JSON.parse(clean)]; }
    catch {
      docs = clean.split("\n").flatMap(line => { try { return [JSON.parse(line)]; } catch { return []; } });
    }
    docs.forEach(d => walk(d, ctx));
  }

  window.addEventListener("message", e => {
    if (e.source === window && typeof e.data?.profileSaver === "string") ingest(e.data.profileSaver, e.data.path);
  });

  // The first screen of data is embedded in the HTML rather than fetched.
  const readEmbedded = () =>
    document.querySelectorAll('script[type="application/json"]').forEach(s => ingest(s.textContent));

  const isKind = {
    // live stories only: a story expires after 24 hours
    stories: m => m.product_type === "story" && m.taken_at > Date.now() / 1000 - 86400,
    highlights: m => !!m.album,
    reels: m => !m.album && m.product_type !== "story" && (m.product_type === "clips" || m.fromReelsTab),
    posts: m => !m.album && m.product_type !== "story" && m.product_type !== "clips" && !m.fromReelsTab
  };

  const list = (name, type) => [...media.values()].filter(m => ids[name] && m.ownerId === ids[name] && isKind[type](m));

  return { list, readEmbedded };
})();
