/* Our own suggestion list for every <input list=...> (mohamad 16-12): the phone's
   built-in list opened above the box, covered the page and flickered while typing.
   Shows up to 30 matches under the box; any word typed, Arabic spelling relaxed. */
(function () {
  function norm(s) { return (s || '').toLowerCase().replace(/[أإآ]/g, 'ا').replace(/ة/g, 'ه').replace(/ى/g, 'ي'); }
  function setup(inp) {
    var dl = document.getElementById(inp.getAttribute('list'));
    if (!dl) return;
    var opts = Array.prototype.map.call(dl.options, function (o) { return o.value; });
    inp.removeAttribute('list'); inp.setAttribute('autocomplete', 'off');
    var cs = getComputedStyle(inp), grow = parseFloat(cs.flexGrow) > 0, wrap = document.createElement('div');
    wrap.style.cssText = 'position:relative;' + (grow ? 'flex:' + cs.flex + ';min-width:0;' : cs.display === 'block' || /100%/.test(inp.style.width) ? '' : 'display:inline-block;');
    inp.parentNode.insertBefore(wrap, inp); wrap.appendChild(inp);
    if (grow) { inp.style.width = '100%'; inp.style.boxSizing = 'border-box'; }
    var box = document.createElement('div');
    box.style.cssText = 'display:none;position:absolute;inset-inline:0;top:100%;margin-top:2px;z-index:60;background:#fff;color:#10263A;border:1px solid #D5E2EC;border-radius:10px;max-height:240px;overflow:auto;box-shadow:0 6px 18px rgba(0,0,0,.15);text-align:right';
    wrap.appendChild(box);
    function show() {
      var w = norm(inp.value).split(/\s+/).filter(Boolean), n = 0;
      box.innerHTML = '';
      if (!w.length) { box.style.display = 'none'; return; }
      for (var i = 0; i < opts.length && n < 30; i++) {
        var v = norm(opts[i]);
        if (w.every(function (x) { return v.indexOf(x) >= 0; })) {
          var d = document.createElement('div'); d.textContent = opts[i]; n++;
          d.style.cssText = 'padding:9px 12px;border-bottom:1px solid #EEF2F5;cursor:pointer;font-size:14px';
          d.onmousedown = function (e) { e.preventDefault(); };
          d.onclick = (function (val) { return function () { inp.value = val; box.style.display = 'none'; inp.dispatchEvent(new Event('change', {bubbles: true})); }; })(opts[i]);
          box.appendChild(d);
        }
      }
      box.style.display = n && opts.indexOf(inp.value) < 0 ? 'block' : 'none';
    }
    inp.addEventListener('input', show); inp.addEventListener('focus', show);
    inp.addEventListener('blur', function () { setTimeout(function () { box.style.display = 'none'; }, 150); });
  }
  function all() { document.querySelectorAll('input[list]').forEach(setup); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', all); else all();
})();
