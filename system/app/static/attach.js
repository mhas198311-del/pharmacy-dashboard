/* Voice note / photo / file on a form (mohamad 15-12), like WhatsApp.
   Markup: <div class="att" data-att> with buttons; files go into the hidden
   <input type="file" name="att" multiple>. Photos are shrunk on the phone
   (longest side 1600px, JPEG) before upload. */
(function () {
  var EN = document.documentElement.lang === 'en';
  function T(ar, en) { return EN ? en : ar; }
  function box(el) { return el.closest('[data-att]'); }
  function put(b, file) {
    var inp = b.querySelector('input[name=att]'), dt = new DataTransfer();
    Array.prototype.forEach.call(inp.files, function (f) { dt.items.add(f); });
    dt.items.add(file); inp.files = dt.files; show(b);
    var fm = b.closest('form'), t = fm && fm.querySelector('[name=text]'); if (t) t.required = false;
  }
  function show(b) {
    var inp = b.querySelector('input[name=att]'), list = b.querySelector('.att-l');
    list.innerHTML = '';
    Array.prototype.forEach.call(inp.files, function (f, i) {
      var s = document.createElement('span');
      s.className = 'att-c';
      s.textContent = (/^audio/.test(f.type) ? '🎤 ' : /^image/.test(f.type) ? '📷 ' : '📎 ') + (f.name.length > 18 ? f.name.slice(0, 16) + '…' : f.name) + ' ✕';
      s.onclick = function () {
        var dt = new DataTransfer();
        Array.prototype.forEach.call(inp.files, function (x, j) { if (j !== i) dt.items.add(x); });
        inp.files = dt.files; show(b);
      };
      list.appendChild(s);
    });
  }
  function shrink(file, cb) {
    if (!/^image\/(jpeg|png|webp|heic|heif)/.test(file.type)) return cb(file);
    var img = new Image(), url = URL.createObjectURL(file);
    img.onload = function () {
      var k = Math.min(1, 1600 / Math.max(img.width, img.height)), c = document.createElement('canvas');
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
      c.toBlob(function (bl) {
        cb(bl && bl.size < file.size ? new File([bl], file.name.replace(/\.\w+$/, '') + '.jpg', {type: 'image/jpeg'}) : file);
      }, 'image/jpeg', 0.8);
    };
    img.onerror = function () { cb(file); };
    img.src = url;
  }
  window.attPick = function (btn, accept, capture) {
    var b = box(btn), p = document.createElement('input');
    p.type = 'file'; p.accept = accept || ''; p.multiple = !capture;
    if (capture) p.setAttribute('capture', 'environment');
    p.onchange = function () { Array.prototype.forEach.call(p.files, function (f) { shrink(f, function (x) { put(b, x); }); }); };
    p.click();
  };
  var rec = null;
  window.attRec = function (btn) {
    var b = box(btn);
    if (rec) { rec.stop(); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) { alert(T('التسجيل مش مدعوم على هاد المتصفح', 'Recording is not supported on this browser')); return; }
    navigator.mediaDevices.getUserMedia({audio: true}).then(function (st) {
      var chunks = [], t0 = Date.now(), tick;
      rec = new MediaRecorder(st);
      rec.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
      rec.onstop = function () {
        clearInterval(tick); st.getTracks().forEach(function (x) { x.stop(); });
        var type = rec.mimeType || 'audio/webm', ext = /mp4|aac/.test(type) ? '.m4a' : /ogg/.test(type) ? '.ogg' : '.webm';
        rec = null; btn.textContent = '🎤'; btn.classList.remove('on');
        if (chunks.length) {
          put(b, new File(chunks, 'voice-' + new Date().toISOString().slice(11, 19).replace(/:/g, '') + ext, {type: type.split(';')[0]}));
          if (b.closest('[data-send]')) b.closest('form').submit();   // chat: a voice note goes out at once, like WhatsApp
        }
      };
      rec.start(); btn.classList.add('on');
      tick = setInterval(function () { var s = Math.round((Date.now() - t0) / 1000); btn.textContent = '⏹ ' + Math.floor(s / 60) + ':' + ('0' + s % 60).slice(-2); }, 500);
      btn.textContent = '⏹ 0:00';
    }).catch(function () { alert(T('لازم تسمح للمايكروفون', 'Allow the microphone first')); });
  };
})();
