(() => {
  if (window.__ugcDyHooked) return;
  window.__ugcDyHooked = true;
  window.__ugcDySearch = [];
  window.__ugcDyComments = window.__ugcDyComments || {};

  function handlePayload(urlStr, text) {
    if (!urlStr || !text) return;
    try {
      if (urlStr.includes("/aweme/v1/web/comment/list/")) {
        const u = new URL(urlStr, location.origin);
        const aid = u.searchParams.get("aweme_id");
        if (aid) window.__ugcDyComments[aid] = JSON.parse(text);
      } else if (
        urlStr.includes("/aweme/v1/web/search/item/") ||
        urlStr.includes("/aweme/v1/web/general/search/single/")
      ) {
        const d = JSON.parse(text);
        const list = d.data || d.aweme_list || [];
        if (Array.isArray(list) && list.length > 0) {
          window.__ugcDySearch = list;
        }
      }
    } catch {}
  }

  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__ugcDyUrl = String(url || "");
    return origOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function () {
    this.addEventListener("load", function () {
      handlePayload(this.__ugcDyUrl, this.responseText);
    });
    return origSend.apply(this, arguments);
  };

  const origFetch = window.fetch;
  window.fetch = async function (input) {
    const res = await origFetch.apply(this, arguments);
    try {
      const urlStr = typeof input === "string" ? input : (input && input.url ? input.url : "");
      if (
        urlStr.includes("/aweme/v1/web/comment/list/") ||
        urlStr.includes("/aweme/v1/web/search/item/") ||
        urlStr.includes("/aweme/v1/web/general/search/single/")
      ) {
        res.clone().text().then((t) => handlePayload(urlStr, t)).catch(() => {});
      }
    } catch {}
    return res;
  };
})();
