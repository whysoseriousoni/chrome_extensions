// Runs in the page itself: passes copies of Instagram's own API responses to the extension.
(() => {
  const wanted = url => /\/(graphql|api\/v1)\b/.test(String(url));
  const send = text => window.postMessage({ profileSaver: text, path: location.pathname }, location.origin);

  const realFetch = window.fetch;
  window.fetch = async function (...args) {
    const res = await realFetch.apply(this, args);
    if (wanted(res.url)) res.clone().text().then(send).catch(() => {});
    return res;
  };

  const realOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (wanted(url)) this.addEventListener("load", () => {
      if (this.responseType === "" || this.responseType === "text") send(this.responseText);
    });
    return realOpen.call(this, method, url, ...rest);
  };
})();
