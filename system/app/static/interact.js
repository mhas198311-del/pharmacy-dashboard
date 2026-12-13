/* H2O system — shared interactivity layer for the sample-data screens.
   Defensive, generic behaviours driven by the existing markup so every
   screen responds (tabs, search, expand/collapse, toggles, button feedback)
   without per-screen code. Real data/logic comes with the Galaxy sync. */
(function () {
  "use strict";
  var root = document.getElementById("board") || document.body;
  if (!root) return;

  function txt(el) { return (el.textContent || "").trim(); }

  // ---- 0. Context-aware navigation: wire menu/tab labels to real screens ----
  try {
    var SCREEN = window.SCREEN || "";
    var PC_SECTION = {
      "الرئيسية":"Main","الموردين":"PCSuppliers","النواقص والطلبيات":"PCOrders",
      "المطابقة":"PCMatching","قوائم المستودعات":"PCLists","الفهرسة":"PCFiling",
      "الشيكات":"PCCheques","التقارير":"PCReports","التأمين":"PCInsurance",
      "الموظفين":"PCStaff","الدعاية":"PCMarketing","الإعدادات":"PCSettings",
      "Home":"Main","Suppliers":"PCSuppliers","Shortages & orders":"PCOrders",
      "Matching":"PCMatching","Warehouse lists":"PCLists","Filing":"PCFiling",
      "Cheques":"PCCheques","Reports":"PCReports","Insurance":"PCInsurance",
      "Staff":"PCStaff","Marketing":"PCMarketing","Settings":"PCSettings"
    };
    var ADMIN = {
      "الموردين":"Admin","الطلبيات":"AdminOrders","الشيكات":"AdminCheques",
      "التأمين":"AdminInsurance","الموظفين":"AdminStaff","النقاش":"Community",
      "Suppliers":"Admin","Orders":"AdminOrders","Cheques":"AdminCheques",
      "Insurance":"AdminInsurance","Staff":"AdminStaff","Discussion":"Community"
    };
    var STAFF = {
      "الشغل":"Staff","الرئيسية":"Staff","دوامي":"StaffShifts","طلب صنف":"StaffRequest",
      "قائمة التزويد":"StaffSupply","راتبي":"StaffPay","الملاحظات":"StaffNotes","النقاش":"Community",
      "Work":"Staff","Home":"Staff","My shifts":"StaffShifts","Request item":"StaffRequest",
      "Supply list":"StaffSupply","My pay":"StaffPay","Notes":"StaffNotes","Discussion":"Community"
    };
    var map = /^Admin/.test(SCREEN) ? ADMIN
            : /^Staff/.test(SCREEN) ? STAFF
            : PC_SECTION;
    root.querySelectorAll('a[href="#"], a:not([href])').forEach(function (a) {
      var raw = txt(a);
      // tab labels may carry a trailing count badge ("المطابقة ٣٢"): strip digits
      // (Arabic ٠-٩ and Latin), spaces and parens off the end before matching.
      var t = raw.replace(/[\s\d٠-٩()]+$/, "").trim();
      var target = map[t] || map[raw];
      if (!target) return;
      a.setAttribute("href", "/s/" + target);
      a.dataset.nav = "1";                    // tell the tab handler to let it navigate
      a.style.cursor = "pointer";
    });
  } catch (e) {}

  // ---- 1. Toggle switches (the little pill + knob spans in the mockups) ----
  try {
    root.querySelectorAll("span").forEach(function (s) {
      var st = s.getAttribute("style") || "";
      // a switch track: ~36px wide pill holding one small round knob
      if (/width:\s*36px/.test(st) && /border-radius:\s*10px/.test(st) &&
          s.children.length === 1) {
        s.style.cursor = "pointer";
        s.addEventListener("click", function () {
          var on = s.dataset.on !== "0";
          on = !on; s.dataset.on = on ? "1" : "0";
          s.style.background = on ? "#1572A8" : "#C9D6E0";
          var knob = s.children[0];
          if (knob) {
            knob.style.left = on ? "" : "2px";
            knob.style.right = on ? "2px" : "";
          }
        });
      }
    });
  } catch (e) {}

  // ---- 2. Tab bars: a row of 2+ same-level <a href="#"> or tab spans ----
  try {
    var bars = new Map();
    root.querySelectorAll('a[href="#"], a:not([href])').forEach(function (a) {
      if (a.closest("nav")) return;              // skip side/bottom nav
      var p = a.parentElement; if (!p) return;
      var sibs = Array.prototype.filter.call(p.children, function (c) {
        return c.tagName === "A";
      });
      if (sibs.length >= 2) bars.set(p, sibs);
    });
    bars.forEach(function (sibs) {
      sibs.forEach(function (a) {
        a.style.cursor = "pointer";
        a.addEventListener("click", function (e) {
          if (a.dataset.nav) return;             // real navigation handled elsewhere
          e.preventDefault();
          sibs.forEach(function (b) {
            b.style.fontWeight = ""; b.style.borderBottom = "";
            b.style.color = b.dataset._c || b.style.color;
          });
          a.dataset._c = a.dataset._c || a.style.color;
          a.style.fontWeight = "700";
          a.style.color = "#0B3C5D";
          a.style.borderBottom = "2px solid #1572A8";
        });
      });
    });
  } catch (e) {}

  // ---- 3. Search/filter inputs: filter rows in the nearest table/list ----
  try {
    root.querySelectorAll('input[type="text"], input[type="search"], input:not([type])').forEach(function (inp) {
      var ph = (inp.getAttribute("placeholder") || "");
      if (!/بحث|ابحث|search/i.test(ph) || inp.id === "supq" || inp.dataset.own) return;
      var scope = inp.closest("div[dir], main, section, body") || root;
      var tbl = scope.querySelector("table");
      inp.addEventListener("input", function () {
        var q = inp.value.trim();
        var rows = tbl ? tbl.querySelectorAll("tbody tr, tr") : [];
        rows.forEach(function (r) {
          if (r.querySelector("th")) return;     // keep header
          r.style.display = (!q || txt(r).indexOf(q) !== -1) ? "" : "none";
        });
      });
    });
  } catch (e) {}

  // ---- 4. Expand/collapse: click an arrow (▼ ◄ ▾ ▲) to toggle next block ----
  try {
    root.querySelectorAll("*").forEach(function (el) {
      if (el.children.length) return;
      var t = txt(el);
      if (t === "▼" || t === "◄" || t === "▾" || t === "▲" || t === "⌄") {
        var host = el.closest("tr, li, div");
        if (!host) return;
        el.style.cursor = "pointer";
        el.addEventListener("click", function () {
          var nxt = host.nextElementSibling;
          if (nxt) nxt.style.display = (nxt.style.display === "none") ? "" : "none";
          el.textContent = (el.textContent === "▼" || el.textContent === "▾")
            ? "◄" : (el.textContent === "◄" ? "▼" : el.textContent);
        });
      }
    });
  } catch (e) {}

  // ---- 5. Action-button feedback (sample): press → confirmed state ----
  try {
    var ACT = /^(طلب|حفظ|حفظ المقترح|سداد|اعتمد|اعتمد المقترح|إرسال|ابعت|أكّد|وافقوا|إضافة دفعة|احفظ|دخول|حفظ ✓|احفظ وادخل|Request|Save|Approve|Send|Confirm|Agreed|Login|Paid)/;
    root.querySelectorAll("button").forEach(function (b) {
      var label = txt(b);
      if (!ACT.test(label) || b.type === "submit" || b.hasAttribute("data-real")) return;
      b.addEventListener("click", function (e) {
        e.preventDefault();
        if (b.dataset.done === "1") return;
        b.dataset.done = "1";
        b.dataset.lbl = b.innerHTML;
        b.textContent = document.documentElement.lang === "en" ? "✓ Done" : "✓ تم";
        b.style.background = "#1F8A4C";
        b.style.color = "#fff";
        b.style.borderColor = "#1F8A4C";
        setTimeout(function () {
          b.innerHTML = b.dataset.lbl; b.dataset.done = "";
          b.style.background = ""; b.style.color = ""; b.style.borderColor = "";
        }, 1400);
      });
    });
  } catch (e) {}

  // ---- 6. Matching screen: live search over our real synced items ----
  try {
    if ((window.SCREEN || "") === "PCMatching") {
      var inp = null;
      root.querySelectorAll("input").forEach(function (el) {
        var ph = el.getAttribute("placeholder") || "";
        if (/أصنافنا|اكتب اسم جديد|our items|new name/i.test(ph)) inp = el;
      });
      if (inp) {
        inp.removeAttribute("disabled");
        var box = document.createElement("div");
        box.style.cssText = "position:absolute;z-index:50;background:#fff;border:1px solid #D5E2EC;" +
          "border-radius:8px;box-shadow:0 6px 20px rgba(11,60,93,.15);max-height:260px;overflow:auto;" +
          "min-width:340px;display:none;font-size:14px";
        document.body.appendChild(box);
        function place() {
          var r = inp.getBoundingClientRect();
          box.style.left = r.left + "px";
          box.style.top = (r.bottom + window.scrollY + 4) + "px";
          box.style.width = r.width + "px";
        }
        function hide() { box.style.display = "none"; }
        var t = null, seq = 0;
        inp.addEventListener("input", function () {
          var q = inp.value.trim();
          if (t) clearTimeout(t);
          if (q.length < 2) { hide(); return; }
          var my = ++seq;
          t = setTimeout(function () {
            fetch("/api/items?q=" + encodeURIComponent(q), { credentials: "same-origin" })
              .then(function (r) { return r.json(); })
              .then(function (d) {
                if (my !== seq) return;            // ignore stale responses
                var items = (d && d.items) || [];
                if (!items.length) {
                  box.innerHTML = '<div style="padding:10px 12px;color:#6B7C8C">' + (document.documentElement.lang === 'en' ? 'No results' : 'ما في نتيجة') + '</div>';
                } else {
                  box.innerHTML = items.map(function (it) {
                    return '<div class="h2o-hit" data-no="' + it.no + '" ' +
                      'style="padding:9px 12px;border-bottom:1px solid #EEF3F7;cursor:pointer;display:flex;gap:10px;align-items:center">' +
                      '<span dir="ltr" style="font-weight:600;flex-grow:1;text-align:right">' +
                      (it.name || "") + '</span>' +
                      '<span style="color:#6B7C8C;font-size:12px">' + (document.documentElement.lang === 'en' ? 'No. ' : 'رقم ') + it.no + '</span></div>';
                  }).join("");
                }
                place(); box.style.display = "block";
              })
              .catch(function () { hide(); });
          }, 250);
        });
        box.addEventListener("click", function (e) {
          var hit = e.target.closest(".h2o-hit"); if (!hit) return;
          var name = hit.querySelector("span") ? hit.querySelector("span").textContent : "";
          inp.value = name; hide(); inp.focus();
        });
        document.addEventListener("click", function (e) {
          if (e.target !== inp && !box.contains(e.target)) hide();
        });
        window.addEventListener("resize", place);
      }
    }
  } catch (e) {}
})();
