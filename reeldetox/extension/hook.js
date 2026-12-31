// Runs inside Instagram's page. Copies media chunks as the page hands them to
// the player, which is before they are shown. It reads only: no Instagram API
// calls, no changes to what the page receives.
(() => {
  if (window.__reeldetoxHook || !window.MediaSource) return;
  window.__reeldetoxHook = true;
  const sources = new WeakMap(), buffers = new WeakMap();
  let next = 1;
  const post = (msg, transfer = []) =>
    window.postMessage({ __reeldetox: 1, ...msg }, location.origin, transfer);
  const idOf = (ms) => {
    if (!sources.has(ms)) sources.set(ms, `ms${next++}`);
    return sources.get(ms);
  };
  const wrap = (proto, name, before, after) => {
    const original = proto[name];
    proto[name] = function (...args) {
      try { before?.call(this, args); } catch { /* never break playback */ }
      const result = original.apply(this, args);
      try { after?.call(this, args, result); } catch { /* same */ }
      return result;
    };
  };

  wrap(URL, 'createObjectURL', null, (args, url) => {
    if (args[0] instanceof MediaSource) post({ t: 'open', stream: idOf(args[0]), url });
  });
  wrap(MediaSource.prototype, 'addSourceBuffer', null, function (args, sb) {
    buffers.set(sb, { stream: idOf(this), track: `t${next++}`, mime: String(args[0]) });
  });
  wrap(SourceBuffer.prototype, 'changeType', null, function (args) {
    const b = buffers.get(this);
    if (b) b.mime = String(args[0]);
  });
  wrap(SourceBuffer.prototype, 'abort', function () {
    const b = buffers.get(this);
    if (b) b.aborted = true;
  });
  wrap(SourceBuffer.prototype, 'appendBuffer', function (args) {
    const b = buffers.get(this), d = args[0];
    if (!b || !d) return;
    const bytes = ArrayBuffer.isView(d)
      ? d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength) : d.slice(0);
    post({ t: 'chunk', stream: b.stream, track: b.track, mime: b.mime,
           offset: this.timestampOffset || 0, abort: !!b.aborted, bytes }, [bytes]);
    b.aborted = false;
  });
  wrap(MediaSource.prototype, 'endOfStream', null, function () {
    post({ t: 'end', stream: idOf(this) });
  });
})();
