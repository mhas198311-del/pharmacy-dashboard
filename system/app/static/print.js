/* Clean A4 print: copies a table off the scaled screen into its own page
   with the H2O header, a title, optional letter text and a signature. */
function h2oPrint(o) {
  var src = typeof o.table === 'string' ? document.querySelector(o.table) : o.table;
  if (!src) { alert('ما في جدول للطباعة'); return; }
  var t = src.cloneNode(true);
  t.querySelectorAll('button,select,input,form:empty,script').forEach(function (e) { e.remove(); });
  t.removeAttribute('style'); t.querySelectorAll('[style]').forEach(function (e) {
    var keep = /text-align:\s*right|font-weight:\s*700|color:#C62828/.exec(e.getAttribute('style'));
    e.setAttribute('style', keep ? keep[0] : '');
  });
  var d = new Date(), date = d.getDate() + '/' + (d.getMonth() + 1) + '/' + d.getFullYear();
  var logo = location.origin + '/static/h2o-logo.png';
  var esc = function (s) { var x = document.createElement('div'); x.textContent = s || ''; return x.innerHTML; };
  var html = '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>' + esc(o.title) + '</title>' +
    '<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;600;700&display=swap" rel="stylesheet">' +
    '<style>@page{size:A4;margin:14mm 12mm 16mm}*{box-sizing:border-box}body{margin:0;font-family:"IBM Plex Sans Arabic",system-ui,sans-serif;color:#10263A;font-size:13px}' +
    'header{display:flex;justify-content:space-between;align-items:center;border-bottom:3px solid #0B3C5D;padding-bottom:10px;margin-bottom:16px}' +
    'header img{height:58px}.who{text-align:left;font-size:12px;color:#4A5D6E;line-height:1.6}' +
    'h1{font-size:20px;color:#0B3C5D;margin:0 0 4px}.sub{color:#4A5D6E;margin-bottom:14px}.letter{line-height:1.9;margin:0 0 14px;white-space:pre-line}' +
    'table{width:100%;border-collapse:collapse;font-size:12px}th{background:#E3F1FA;color:#0B3C5D;font-weight:700;padding:6px;border:1px solid #C9DCEA;-webkit-print-color-adjust:exact;print-color-adjust:exact}' +
    'td{padding:5px 6px;border:1px solid #DDE7EF;text-align:center}tr{break-inside:avoid}thead{display:table-header-group}' +
    '.sign{margin-top:36px;display:flex;justify-content:space-between}.sign div{min-width:200px;text-align:center;border-top:1px solid #10263A;padding-top:6px}' +
    '.bar{position:fixed;bottom:12px;left:12px}.bar button{font:inherit;padding:6px 14px;border-radius:8px;border:1px solid #1572A8;background:#1572A8;color:#fff;cursor:pointer}' +
    '@media print{.bar{display:none}}</style></head><body>' +
    '<div class="bar"><button onclick="print()">طباعة / PDF</button></div>' +
    '<header><img src="' + logo + '" alt="H2O"><div class="who"><b>صيدلية H2O</b><br>التاريخ: ' + date + '</div></header>' +
    (o.to ? '<p class="letter"><b>' + esc(o.to) + '</b></p>' : '') +
    '<h1>' + esc(o.title) + '</h1>' + (o.sub ? '<div class="sub">' + esc(o.sub) + '</div>' : '') +
    (o.letter ? '<p class="letter">' + esc(o.letter) + '</p>' : '') + t.outerHTML +
    (o.after ? '<p class="letter" style="margin-top:14px">' + esc(o.after) + '</p>' : '') +
    (o.sign ? '<div class="sign"><span></span><div>' + esc(o.sign) + '</div></div>' : '') +
    '</body></html>';
  var w = window.open('', '_blank');
  w.document.write(html); w.document.close();
  w.onload = function () { setTimeout(function () { w.print(); }, 300); };
}
