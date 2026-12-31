chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  chrome.downloads.download(
    { url: msg.url, filename: msg.filename, conflictAction: "uniquify" },
    id => reply({ ok: id !== undefined, error: chrome.runtime.lastError?.message })
  );
  return true; // reply is async
});
