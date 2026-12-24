/* NEXSPORT AdSense loader — safely stays inactive until real IDs are configured. */
(function () {
  "use strict";
  const cfg = window.NEXSPORT_ADS_CONFIG || {};
  const validPublisher = /^ca-pub-\d{16}$/.test(String(cfg.publisherId || ""));
  const placements = ["top", "content", "bottom"];
  const validSlots = placements.every((key) => /^\d{6,}$/.test(String((cfg.slots || {})[key] || "")));
  if (cfg.enabled !== true || !validPublisher || !validSlots) return;

  const client = cfg.publisherId;
  document.querySelectorAll(".ad-wrap[data-ad-placement]").forEach((wrap) => {
    const key = wrap.dataset.adPlacement;
    const slot = cfg.slots[key];
    const ins = wrap.querySelector("ins.adsbygoogle");
    if (!slot || !ins) return;
    ins.setAttribute("data-ad-client", client);
    ins.setAttribute("data-ad-slot", slot);
    wrap.classList.add("is-active");
  });

  const script = document.createElement("script");
  script.async = true;
  script.crossOrigin = "anonymous";
  script.src = "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=" + encodeURIComponent(client);
  script.onload = function () {
    document.querySelectorAll(".ad-wrap.is-active ins.adsbygoogle").forEach((unit) => {
      try { (window.adsbygoogle = window.adsbygoogle || []).push({}); }
      catch (err) { console.warn("AdSense unit gagal dimuat:", err); }
    });
  };
  script.onerror = function () { console.warn("Google AdSense script tidak dapat dimuat."); };
  document.head.appendChild(script);
})();
