/* ℹ️ next to an item: its bonuses and discounts of the last 12 months (mohamad 15-12).
   Loaded only when tapped, so the lists stay light. */
window.h2oDeals = function (no, name, ev) {
  if (ev) { ev.stopPropagation(); ev.preventDefault(); }
  var o = document.getElementById('h2o-deals');
  if (!o) {
    o = document.createElement('div'); o.id = 'h2o-deals';
    o.style.cssText = 'position:fixed;inset:0;background:rgba(11,60,93,.35);z-index:999;display:flex;align-items:center;justify-content:center;padding:12px';
    o.innerHTML = '<div style="background:#fff;border-radius:12px;max-width:520px;width:100%;max-height:80vh;overflow:auto;padding:12px 14px;box-shadow:0 8px 30px rgba(0,0,0,.25)" dir="rtl"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center;margin-bottom:6px"><b class="dn" dir="ltr" style="color:#0B3C5D"></b><span style="cursor:pointer;font-size:20px;padding:0 6px" onclick="this.closest(\'#h2o-deals\').style.display=\'none\'">✕</span></div><div class="db"></div></div>';
    o.onclick = function (e) { if (e.target === o) o.style.display = 'none'; };
    document.body.appendChild(o);
  }
  o.querySelector('.dn').textContent = name || ''; o.querySelector('.db').textContent = '…';
  o.style.display = 'flex';
  fetch('/deals/' + encodeURIComponent(no)).then(function (r) { return r.text(); })
    .then(function (h) { o.querySelector('.db').innerHTML = h; });
};
