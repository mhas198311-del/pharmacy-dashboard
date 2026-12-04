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
      "الموظفين":"PCStaff","الدعاية":"PCMarketing","الإعدادات":"PCSettings"
    };
    var ADMIN = {
      "الموردين":"Admin","الطلبيات":"AdminOrders","الشيكات":"AdminCheques",
      "التأمين":"AdminInsurance","الموظفين":"AdminStaff","النقاش":"Community"
    };
    var STAFF = {
      "الشغل":"Staff","الرئيسية":"Staff","دوامي":"StaffShifts","طلب صنف":"StaffRequest",
      "قائمة التزويد":"StaffSupply","راتبي":"StaffPay","الملاحظات":"StaffNotes","النقاش":"Community"
    };
    var map = /^Admin/.test(SCREEN) ? ADMIN
            : /^Staff/.test(SCREEN) ? STAFF
            : PC_SECTION;
    root.querySelectorAll('a[href="#"], a:not([href])').forEach(function (a) {
      var t = txt(a), target = map[t];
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
      if (!/بحث|ابحث|search/i.test(ph)) return;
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
    var ACT = /^(طلب|حفظ|حفظ المقترح|سداد|اعتمد|اعتمد المقترح|إرسال|ابعت|أكّد|وافقوا|إضافة دفعة|احفظ|دخول|حفظ ✓|احفظ وادخل)/;
    root.querySelectorAll("button").forEach(function (b) {
      var label = txt(b);
      if (!ACT.test(label)) return;
      b.addEventListener("click", function (e) {
        e.preventDefault();
        if (b.dataset.done === "1") return;
        b.dataset.done = "1";
        b.dataset.lbl = b.innerHTML;
        b.textContent = "✓ تم";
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
})();
