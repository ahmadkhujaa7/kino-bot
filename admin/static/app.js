/* Kino bot admin panel — kichik yordamchi skriptlar */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  // Mobil menyu
  $$("[data-nav-toggle]").forEach(b => b.addEventListener("click", () => document.body.classList.toggle("nav-open")));
  document.addEventListener("click", e => {
    if (document.body.classList.contains("nav-open") && !e.target.closest(".side, [data-nav-toggle]")) {
      document.body.classList.remove("nav-open");
    }
  });

  // Toastlar
  window.toast = function (msg, type = "success") {
    let box = $(".toasts");
    const t = document.createElement("div");
    t.className = "toast " + type;
    t.textContent = msg;
    box.appendChild(t);
    hideLater(t);
  };
  function hideLater(t) {
    setTimeout(() => { t.classList.add("hide"); setTimeout(() => t.remove(), 300); }, 5000);
  }
  $$(".toast").forEach(hideLater);

  // Nusxalash
  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-copy]");
    if (!b) return;
    try { await navigator.clipboard.writeText(b.dataset.copy); }
    catch (_) {
      const ta = document.createElement("textarea"); ta.value = b.dataset.copy;
      document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    toast("Nusxalandi: " + b.dataset.copy);
  });

  // Tasdiqlash
  $$("form[data-confirm]").forEach(f => f.addEventListener("submit", e => {
    if (!confirm(f.dataset.confirm)) e.preventDefault();
  }));
  $$("[data-confirm-btn]").forEach(b => b.addEventListener("click", e => {
    if (!confirm(b.dataset.confirmBtn)) e.preventDefault();
  }));

  // Yangi 5 xonali kod
  $$("[data-newcode]").forEach(b => b.addEventListener("click", async () => {
    const r = await fetch(b.dataset.url || "api/new-code");
    if (r.ok) { const j = await r.json(); const inp = $(b.dataset.newcode); inp.value = j.code; inp.focus(); inp.dispatchEvent(new Event("input")); }
  }));

  // ---------- Telegram HTML → xavfsiz preview ----------
  const MAP = { b: "b", strong: "b", i: "i", em: "i", u: "u", ins: "u", s: "s", strike: "s", del: "s",
                code: "code", pre: "pre", a: "a", "tg-spoiler": "span", blockquote: "blockquote", span: "span" };
  function tgPreview(src) {
    const doc = new DOMParser().parseFromString("<div>" + (src || "") + "</div>", "text/html");
    const out = document.createElement("div");
    (function walk(from, to) {
      from.childNodes.forEach(n => {
        if (n.nodeType === 3) {
          n.textContent.split("\n").forEach((part, i) => {
            if (i) to.appendChild(document.createElement("br"));
            to.appendChild(document.createTextNode(part));
          });
        } else if (n.nodeType === 1) {
          const tag = n.tagName.toLowerCase();
          if (!MAP[tag]) { walk(n, to); return; }
          const el = document.createElement(MAP[tag]);
          if (tag === "a") {
            const h = n.getAttribute("href") || "";
            if (/^(https?|tg):\/\//.test(h)) el.href = h;
            el.target = "_blank"; el.rel = "noopener";
          }
          if (tag === "tg-spoiler" || tag === "span") el.className = "spoiler";
          to.appendChild(el); walk(n, el);
        }
      });
    })(doc.body.firstChild, out);
    return out;
  }
  const visibleLen = src => new DOMParser().parseFromString("<div>" + (src || "") + "</div>", "text/html").body.textContent.length;

  // ---------- Xabar yozish sahifasi ----------
  window.initComposer = function () {
    const form = $("#composer");
    const modeInp = $("#mode"), text = $("#text"), file = $("#media"), btnInp = $("#buttons");
    const asDoc = $("input[name=as_document]"), reuse = $("[data-reuse]");
    let rows;
    try { rows = JSON.parse(btnInp.value || "[]"); } catch (_) { rows = []; }

    // Tablar
    $$("[data-tabs] button").forEach(b => b.addEventListener("click", () => {
      modeInp.value = b.dataset.mode;
      $$("[data-tabs] button").forEach(x => x.classList.toggle("on", x === b));
      $$("[data-pane]").forEach(p => p.hidden = p.dataset.pane !== b.dataset.mode);
      render();
    }));

    // Formatlash tugmalari
    function wrap(open, close) {
      const s = text.selectionStart, e = text.selectionEnd, v = text.value;
      text.value = v.slice(0, s) + open + v.slice(s, e) + close + v.slice(e);
      text.focus(); text.selectionStart = s + open.length; text.selectionEnd = e + open.length;
      render();
    }
    $$("[data-wrap]").forEach(b => b.addEventListener("click", () => wrap(`<${b.dataset.wrap}>`, `</${b.dataset.wrap}>`)));
    $("[data-link]").addEventListener("click", () => {
      const url = prompt("Havola (https://...)", "https://");
      if (url && /^https?:\/\/.+/.test(url)) wrap(`<a href="${url.replace(/"/g, "%22")}">`, "</a>");
    });

    // Fayl
    const dz = $("[data-dropzone]");
    ["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, () => dz.classList.add("drag")));
    ["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, () => dz.classList.remove("drag")));
    file.addEventListener("change", () => {
      const f = file.files[0];
      $("[data-dz-label]").innerHTML = f ? `<b>${f.name.replace(/</g, "&lt;")}</b> · ${(f.size / 1048576).toFixed(1)} MB` : "<b>Faylni tanlang</b> yoki shu yerga tashlang";
      if (f && f.size > 50 * 1048576) toast("Fayl 50 MB dan katta — «Kanal postidan» usulidan foydalaning", "error");
      if (f && reuse) reuse.checked = false;
      render();
    });
    [asDoc, reuse].forEach(x => x && x.addEventListener("change", render));
    text.addEventListener("input", render);

    // Tugmalar konstruktori
    const builder = $("#builder");
    function sync() { btnInp.value = JSON.stringify(rows); $("#builder-empty").hidden = rows.length > 0; renderPreview(); }
    function drawBuilder() {
      builder.innerHTML = "";
      rows.forEach((row, ri) => {
        const r = document.createElement("div"); r.className = "brow";
        const head = document.createElement("div"); head.className = "brow-head"; head.textContent = (ri + 1) + "-qator";
        r.appendChild(head);
        row.forEach((btn, bi) => {
          const it = document.createElement("div"); it.className = "bitem";
          it.innerHTML = `<input type="text" placeholder="Tugma matni" maxlength="64"><input type="url" placeholder="https://...">
            <button type="button" class="btn-icon red" title="O'chirish"><svg class="i" viewBox="0 0 24 24"><path d="M18 6 6 18M6 6l12 12"/></svg></button>`;
          const [t, u] = it.querySelectorAll("input");
          t.value = btn.text || ""; u.value = btn.url || "";
          t.addEventListener("input", () => { btn.text = t.value; sync(); });
          u.addEventListener("input", () => { btn.url = u.value; sync(); });
          it.querySelector("button").addEventListener("click", () => {
            row.splice(bi, 1); if (!row.length) rows.splice(ri, 1); drawBuilder(); sync();
          });
          r.appendChild(it);
        });
        const add = document.createElement("button");
        add.type = "button"; add.className = "btn sm ghost"; add.textContent = "+ Shu qatorga yana tugma";
        add.addEventListener("click", () => { row.push({ text: "", url: "" }); drawBuilder(); sync(); });
        r.appendChild(add);
        builder.appendChild(r);
      });
      sync();
    }
    $("[data-add-row]").addEventListener("click", () => { rows.push([{ text: "", url: "" }]); drawBuilder(); });
    form.addEventListener("submit", () => {
      rows = rows.map(r => r.filter(b => b.text.trim() && b.url.trim())).filter(r => r.length);
      btnInp.value = JSON.stringify(rows);
    });

    // Preview
    let objUrl = null;
    function renderPreview() {
      const kb = $("#pv-kb"); kb.innerHTML = "";
      rows.forEach(row => {
        const btns = row.filter(b => (b.text || "").trim());
        if (!btns.length) return;
        const r = document.createElement("div"); r.className = "kr";
        btns.forEach(b => { const s = document.createElement("span"); s.textContent = b.text; r.appendChild(s); });
        kb.appendChild(r);
      });
    }
    function render() {
      const media = $("#pv-media"), txt = $("#pv-text");
      media.innerHTML = ""; txt.innerHTML = "";
      if (modeInp.value === "copy") {
        media.innerHTML = '<div class="copy-ph">📎 Kanal postining nusxasi shu yerda bo\'ladi</div>';
      } else {
        const f = file.files[0];
        const useReuse = !f && reuse && reuse.checked;
        let kind = null, src = null, name = "";
        if (f) {
          if (objUrl) URL.revokeObjectURL(objUrl);
          objUrl = URL.createObjectURL(f); src = objUrl; name = f.name;
          kind = f.type.startsWith("image/") ? "photo" : f.type.startsWith("video/") ? "video" : "document";
        } else if (useReuse) { src = reuse.dataset.src; kind = reuse.dataset.type; name = "fayl"; }
        if (asDoc && asDoc.checked && kind) kind = "document";
        if (kind === "photo") media.innerHTML = `<img src="${src}" alt="">`;
        else if (kind === "video") media.innerHTML = `<video src="${src}" muted></video>`;
        else if (kind) { const d = document.createElement("div"); d.className = "ph"; d.textContent = "📄 " + name; media.appendChild(d); }
        if (text.value.trim()) txt.appendChild(tgPreview(text.value));
        else if (!kind) txt.innerHTML = '<span class="muted">Xabar matni shu yerda ko\'rinadi</span>';

        const limit = kind ? 1024 : 4096, n = visibleLen(text.value);
        $("#count").textContent = n; $("#limit").textContent = limit;
        $(".counter").style.color = n > limit ? "var(--danger)" : "";
      }
      renderPreview();
    }
    // Auditoriya soni (premiumlarsiz / hammasi)
    const skip = $("[data-skip-premium]"), sendBtn = $("[data-aud-all]");
    function aud() {
      const n = skip && skip.checked ? sendBtn.dataset.audNp : sendBtn.dataset.audAll;
      const f = String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
      $("#aud").textContent = f;
      sendBtn.dataset.confirmBtn = `Xabar ${f} ta foydalanuvchiga yuborilsinmi?`;
    }
    skip && skip.addEventListener("change", aud);
    aud();
    drawBuilder();
    render();
  };

  // ---------- Yuborish holatini kuzatish ----------
  window.pollBroadcast = function () {
    const card = $("#progress-card");
    if (!card || !["pending", "running"].includes(card.dataset.status)) return;
    const fmt = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    const timer = setInterval(async () => {
      try {
        const r = await fetch(card.dataset.statusUrl); if (!r.ok) return;
        const s = await r.json();
        $("#k-sent").textContent = fmt(s.sent); $("#k-failed").textContent = fmt(s.failed); $("#k-total").textContent = fmt(s.total);
        $("#bar").style.width = (s.total ? (s.sent + s.failed) / s.total * 100 : 0) + "%";
        if (s.status !== card.dataset.status) { clearInterval(timer); location.reload(); }
      } catch (_) {}
    }, 2000);
  };
})();

/* ---------- Yangilanish sahifasi ---------- */
window.initSystem = function (checkUrl, statusUrl) {
  const $ = s => document.querySelector(s);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const LABELS = { success: ["b-ok", "Muvaffaqiyatli"], up_to_date: ["b-off", "Yangilik yo'q"], failed: ["b-err", "Xato"],
                   rolled_back: ["b-wait", "Eski versiya tiklandi"], running: ["b-run", "Bajarilmoqda"], queued: ["b-run", "Navbatda"] };

  const btn = $("#check-btn");
  btn && btn.addEventListener("click", async () => {
    const box = $("#check-result");
    btn.disabled = true; box.innerHTML = "⏳ GitHub tekshirilmoqda...";
    try {
      const r = await fetch(checkUrl); const j = await r.json();
      if (!j.ok) { box.innerHTML = `<div class="note warn" style="margin:0">❌ ${esc(j.error)}</div>`; return; }
      if (!j.commits.length) { box.innerHTML = "✅ Siz eng oxirgi versiyadasiz."; $("#update-form").hidden = true; return; }
      box.innerHTML = `<div style="margin-bottom:8px"><b>${j.commits.length} ta yangilik</b>${j.remote_version ? ` · v${esc(j.remote_version)}` : ""}</div>
        <ul class="list">${j.commits.map(c => `<li><code>${esc(c.short)}</code><div class="grow">${esc(c.subject)}<small>${esc(c.date)}</small></div></li>`).join("")}</ul>`;
      $("#update-form").hidden = false;
    } catch (e) { box.textContent = "Tarmoq xatosi: " + e; }
    finally { btn.disabled = false; }
  });

  const card = $("#progress");
  if (!card || card.dataset.active !== "1") return;
  let misses = 0;
  const tick = async () => {
    try {
      const r = await fetch(statusUrl, { cache: "no-store" });
      if (!r.ok) throw new Error(r.status);
      const s = await r.json(); misses = 0;
      card.hidden = false;
      $("#p-steps").innerHTML = (s.steps || []).map(x => `<li><small class="muted" style="width:60px">${esc(x.t.slice(11))}</small><div class="grow">${esc(x.msg)}</div></li>`).join("");
      const lb = LABELS[s.state] || ["b-off", s.state]; const st = $("#p-state"); st.className = "badge " + lb[0]; st.textContent = lb[1];
      if (!["queued", "running"].includes(s.state)) { setTimeout(() => location.reload(), 1200); return; }
    } catch (_) {
      misses++;  // panel qayta ishga tushayotgan bo'lishi mumkin
      $("#p-wait").hidden = false;
      if (misses > 1) $("#p-wait").textContent = "🔄 Panel qayta ishga tushmoqda, kuting...";
    }
    setTimeout(tick, 2000);
  };
  tick();
};

/* ---------- Yorug' / qorong'i mavzu ---------- */
document.querySelectorAll("[data-theme-toggle]").forEach(b => b.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch (_) {}
}));

/* ---------- Yon menyu: botni qidirish (botlar ko'p bo'lsa) ---------- */
document.querySelectorAll("[data-chat-search]").forEach(inp => inp.addEventListener("input", () => {
  const q = inp.value.trim().toLowerCase().replace(/^@/, "");
  document.querySelectorAll("[data-chat]").forEach(a => { a.hidden = !!q && !a.dataset.chat.includes(q); });
}));

/* ---------- Bot qo'shish: «sozlamalarni ko'chirish» faqat tanlangan turdagi botlarni ko'rsatadi ---------- */
(() => {
  const field = document.querySelector("[data-copy-field]");
  if (!field) return;
  const sel = field.querySelector("select");
  const apply = () => {
    const t = (document.querySelector("[data-type-pick]:checked") || {}).value;
    let any = false;
    sel.querySelectorAll("option[data-type]").forEach(o => {
      o.hidden = o.disabled = o.dataset.type !== t;
      if (!o.hidden) any = true;
    });
    if (sel.selectedOptions[0] && sel.selectedOptions[0].disabled) sel.value = "";
    field.hidden = !any;
  };
  document.querySelectorAll("[data-type-pick]").forEach(r => r.addEventListener("change", apply));
  apply();
})();

/* ---------- Kino kodi: band yoki bo'sh ekanini yozayotganda tekshirish ---------- */
document.querySelectorAll("[data-code-check]").forEach(inp => {
  const out = document.getElementById("code-status");
  const initial = inp.value.trim();
  let timer, seq = 0;
  const check = async () => {
    const v = inp.value.trim();
    if (!v) { out.textContent = ""; out.className = "code-status"; inp.setCustomValidity(""); return; }
    if (inp.dataset.movieId && v === initial) { out.textContent = "Joriy kod"; out.className = "code-status"; inp.setCustomValidity(""); return; }
    const my = ++seq;
    try {
      const r = await fetch(inp.dataset.codeCheck + "?code=" + encodeURIComponent(v) + "&id=" + (inp.dataset.movieId || ""));
      const j = await r.json();
      if (my !== seq) return;  // eskirgan javob
      out.textContent = (j.ok ? "✓ " : "✕ ") + j.msg;
      out.className = "code-status " + (j.ok ? "ok" : "bad");
      inp.setCustomValidity(j.ok ? "" : j.msg);
    } catch (_) { out.textContent = ""; inp.setCustomValidity(""); }
  };
  inp.addEventListener("input", () => { inp.value = inp.value.replace(/\D/g, ""); clearTimeout(timer); timer = setTimeout(check, 250); });
  if (!inp.dataset.movieId) check();
});
