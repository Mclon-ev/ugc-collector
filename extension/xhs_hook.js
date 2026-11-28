(() => {
  if (window.__ugcXhsHooked) return;
  window.__ugcXhsHooked = true;
  window.__ugcXhsComments = window.__ugcXhsComments || {};

  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__ugcUrl = String(url || "");
    return origOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function () {
    this.addEventListener("load", function () {
      try {
        if (this.__ugcUrl && this.__ugcUrl.includes("/api/sns/web/v2/comment/page") && this.responseText) {
          const u = new URL(this.__ugcUrl, location.origin);
          const nid = u.searchParams.get("note_id");
          if (nid) window.__ugcXhsComments[nid] = JSON.parse(this.responseText);
        }
      } catch {}
    });
    return origSend.apply(this, arguments);
  };

  const origFetch = window.fetch;
  window.fetch = async function (input) {
    const res = await origFetch.apply(this, arguments);
    try {
      const urlStr = typeof input === "string" ? input : (input && input.url ? input.url : "");
      if (urlStr.includes("/api/sns/web/v2/comment/page")) {
        const u = new URL(urlStr, location.origin);
        const nid = u.searchParams.get("note_id");
        if (nid) res.clone().json().then((d) => { window.__ugcXhsComments[nid] = d; }).catch(() => {});
      }
    } catch {}
    return res;
  };
})();
