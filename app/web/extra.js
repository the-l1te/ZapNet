"use strict";
(() => {
const css = document.createElement("style");
css.textContent = `.zx-full{position:fixed;inset:0;z-index:9999;background:#08080a;color:#fff;transition:opacity .7s;font-weight:700;text-align:center}
.zx-logo{position:absolute;left:50%;top:45%;width:200px;height:200px;margin:-100px}.zx-logo img{position:absolute;inset:0;width:100%}
.zx-t{position:absolute;top:calc(45% + 130px);width:100%;font-size:26px;white-space:pre}.zx-t span{display:inline-block}
.zx-bar{position:fixed;left:16px;right:16px;bottom:16px;z-index:900;background:#151518;color:#fff;border:1px solid #555;padding:10px 14px;display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.zx-bar[hidden]{display:none}@media(min-width:1000px){div.zx-bar[role=status]{left:284px}}.zx-ring{position:fixed;z-index:10000;pointer-events:none;border:4px solid #fff;border-radius:8px;box-shadow:0 0 0 9999px rgba(0,0,0,.78),0 0 30px #fff;animation:zxp 1s infinite alternate}@keyframes zxp{to{border-color:#888}}
.zx-card{position:fixed;margin:0;width:380px;max-width:calc(100vw - 24px);background:#fff;color:#000;border:0;border-radius:10px;padding:20px;font-size:17px;z-index:10001}.zx-card::backdrop{background:none}.zx-card h2{font-size:20px;margin:0 0 8px}.zx-card button{background:#000;color:#fff;border:0;padding:10px 18px;cursor:pointer;margin-top:12px}
.zx-block{position:fixed;inset:0;z-index:9998}.zx-block[hidden]{display:none}
@media(max-width:920px){header.ls-topbar{flex-wrap:wrap}div.zx-tools{flex-basis:100%}}
@media(max-width:560px),(max-height:560px){header.ls-topbar{position:static}}
@media(max-height:560px){div.zx-card{padding:12px 16px;font-size:15px}.zx-card h2{font-size:17px;margin:0 0 4px}.zx-card p{margin:4px 0}.zx-card button{margin-top:6px;padding:8px 14px}}
div.zx-bar.zx-up{bottom:auto;top:12px;left:50%;right:auto;transform:translateX(-50%);width:min(560px,calc(100vw - 24px));z-index:9000;box-shadow:0 12px 40px #000}
.zx-up span{flex:1 1 220px}.zx-up progress{width:100%;height:6px;appearance:none;border:0;background:#2a2a2e}.zx-up progress::-webkit-progress-bar{background:#2a2a2e}.zx-up progress::-webkit-progress-value{background:#fff;transition:width .3s}.zx-up progress::-moz-progress-bar{background:#fff}
.zx-bar button:not(.btn){background:none;color:#fff;border:1px solid #777;padding:6px 12px;cursor:pointer}`;
document.head.append(css);
const wait = ms => new Promise(r => setTimeout(r, ms));
const quint = "cubic-bezier(.22,1,.36,1)";
function screen(text) {
  const o = document.createElement("div"); o.className = "zx-full";
  o.innerHTML = '<div class="zx-logo">' + '<img src="/assets/arrow.png" alt="">'.repeat(6) + '</div><div class="zx-t"></div>';
  [...text].forEach(c => { const s = document.createElement("span"); s.textContent = c === " " ? "\u00a0" : c; o.lastChild.append(s); });
  document.body.append(o);
  return {o, logo: o.firstChild, arrows: [...o.firstChild.children], letters: [...o.lastChild.children]};
}
const close = async o => { o.style.opacity = 0; await wait(700); o.remove(); };
async function loader(ready) {
  const s = screen("LAST STUDIO"), t0 = performance.now(); let on = true;
  (function frame(now) {
    const t = (now - t0) / 1000;
    s.logo.style.transform = `rotate(${t * 40}deg)`;
    s.arrows.forEach((a, i) => {
      const p = (Math.sin(t * 4 - i * Math.PI / 3) + 1) / 2;
      a.style.opacity = .2 + .8 * p;
      a.style.transform = `rotate(${i * 60 + (p - .5) * 10}deg) scale(${.94 + .08 * p})`;
    });
    if (on) requestAnimationFrame(frame);
  })(t0);
  await Promise.all([ready, wait(1500)]); await close(s.o); on = false;
}
async function intro() {
  const s = screen("LAST STUDIO");
  s.letters.forEach(l => l.style.opacity = 0);
  s.arrows.forEach((a, i) => a.animate([
    {transform: `rotate(${i * 60 + 90}deg) scale(2.5)`, opacity: 0},
    {transform: `rotate(${i * 60}deg) scale(1)`, opacity: 1}],
    {duration: 1000, delay: i * 120, easing: quint, fill: "both"}));
  s.o.onclick = () => s.o.remove();
  await wait(1700);
  s.logo.animate([{transform: "rotate(0)"}, {transform: "rotate(120deg)"}], {duration: 1200, easing: "cubic-bezier(.83,0,.17,1)", fill: "both"});
  await wait(600);
  s.letters.forEach((l, i) => l.animate([{opacity: 0, letterSpacing: ".6em"}, {opacity: 1, letterSpacing: ".05em"}], {duration: 600, delay: i * 70, easing: quint, fill: "both"}));
  await wait(3200); await close(s.o);
}

const bar = document.createElement("div"); bar.className = "zx-bar"; bar.setAttribute("role", "status"); bar.hidden = true;
document.body.append(bar);
const tools = document.createElement("div"); tools.className = "zx-bar zx-tools";
tools.style.cssText = "position:static;margin:0;padding:6px;border:0;background:none";
tools.innerHTML = '<button class="btn btn--outline btn--sm" id="zxAuto">Автозапуск</button><button class="btn btn--outline btn--sm" id="zxHelp">Обучение</button><select class="input input--sm" id="zxGame"><option value="disabled">Game Filter: выкл</option><option value="all">Game Filter: TCP+UDP</option><option value="tcp">Game Filter: TCP</option><option value="udp">Game Filter: UDP</option></select><button class="btn btn--outline btn--sm" id="zxOff">Завершить работу</button>';
($("topBadges").parentElement || document.body).append(tools);

let last = null, jid = null, since = 0;
const up = document.createElement("div"); up.className = "zx-bar zx-up"; up.hidden = true;
up.innerHTML = '<span></span><button class="btn btn--primary btn--sm" data-go>Обновить</button><button class="btn btn--outline btn--sm" data-later>Позже</button><progress max="100" value="0"></progress>';
document.body.append(up);
let build = null, hiddenVer = null, updating = false;
function showUpdate(u) {
  updating = ["waiting", "downloading", "restarting"].includes(u.state);
  const failed = u.state === "error" && u.latest;
  up.hidden = !(updating || failed || (u.state === "available" && u.latest !== hiddenVer));
  up.querySelector("span").textContent = {
    available: `Вышла версия ${u.latest}. Сейчас стоит ${build}.`,
    waiting: `Вышла версия ${u.latest}. Обновлю, когда закончится текущая задача.`,
    downloading: u.file ? `Обновление до ${u.latest}: файл ${u.done + 1} из ${u.total}, ${u.file.split("/").pop()}` : `Обновление до ${u.latest}: устанавливаю…`,
    restarting: `Версия ${u.latest} установлена. Перезапускаю программу…`,
    error: u.error}[u.state] || "";
  up.querySelector("[data-go]").hidden = !(u.state === "available" || failed);
  up.querySelector("[data-later]").hidden = !(u.state === "available" || failed);
  up.querySelector("[data-go]").textContent = failed ? "Повторить" : "Обновить";
  const p = up.querySelector("progress"); p.hidden = !updating;
  p.value = u.state === "restarting" ? 100 : u.total ? 90 * u.done / u.total : 0;
  up.querySelector("[data-later]").onclick = () => { hiddenVer = u.latest; up.hidden = true; };
}
up.querySelector("[data-go]").onclick = () => api("app_update_apply");
async function watch() {
  if (document.hidden) return setTimeout(watch, 2000);
  try {
    const s = await apiGet("/api/status"); last = s;
    if (build && s.build !== build) { sessionStorage.setItem("zx_updated", s.build); location.reload(); return; }
    build = s.build; showUpdate(s.app_update);
    $("zxHelp").textContent = `Обучение · ${s.build} [Beta]`;
    const gf = s.settings && s.settings.game_filter; if (gf && document.activeElement !== $("zxGame")) $("zxGame").value = gf.mode || gf.status;
    $("zxAuto").textContent = "Автозапуск: " + (s.autostart ? "вкл" : "выкл");
    if (s.job) {
      const j = await apiGet("/api/job/" + s.job.id);
      const done = (j.table || []).map(t => t.name + " " + t.score + "/" + t.total);
      if (jid !== s.job.id) { jid = s.job.id; since = Date.now(); }
      bar.textContent = `${s.job.title}: ${s.job.progress}%, идёт ${Math.round((Date.now() - since) / 1000)} с${j.current ? ". Сейчас: " + j.current : ""}${done.length ? ". Готово: " + done.slice(-3).join(", ") : ""}`;
      const c = document.createElement("button"); c.textContent = "Отменить задачу"; c.onclick = () => api("cancel"); bar.append(c);
      const l = (j.log || []).at(-1); if (l) bar.append(Object.assign(document.createElement("small"), {textContent: String(l.msg || l.text || l), style: "width:100%"}));
      document.querySelectorAll("[data-test]").forEach(b => {
        const r = (j.table || []).find(t => t.name === b.dataset.test);
        b.textContent = r ? `${r.score}/${r.total}` : j.current === b.dataset.test ? "Проверяется…" : "Тест";
      });
      if (!ACTIVE_JOB) { ACTIVE_JOB = {id: s.job.id, type: s.job.type, title: s.job.title, panels: jobPanels(s.job.type)}; pollJob(); }
    }
    bar.hidden = !s.job;
  } catch (e) { if (updating) { setTimeout(watch, 1000); return; } bar.hidden = false; bar.textContent = "Нет связи с программой. Статусы устарели: запустите ZapretWeb.bat ещё раз."; }
  setTimeout(watch, 1500);
}
$("zxAuto").onclick = async () => {
  const r = await api("autostart", {on: !(last && last.autostart)});
  toast(r.ok ? "Автозапуск изменён" : "Не удалось. Запустите от администратора на Windows", r.ok ? "ok" : "err");
};
$("zxOff").onclick = async () => {
  if (!confirm("Остановить обход, все процессы и закрыть программу?")) return;
  await api("shutdown");
  document.body.innerHTML = '<div class="zx-full" style="padding-top:40vh">Работа завершена. Вкладку можно закрыть.</div>';
};
function help() {
  const tab = t => `.sidenav__item[data-tab=${t}]`;
  const steps = [ // [вкладка, элемент, текст, ждать нажатия]
    ["overview", "#btnStart", "Здесь запуск и остановка обхода."],
    ["strategies", "#btnAutoPick", "Здесь автоподбор стратегии."],
    ["overview", "#zxGame", "Game Filter: обход для игр."],
    ["overview", "#zxOff", "Полное выключение программы."],
    ["overview", tab("strategies"), "Первый запуск. Нажмите «Стратегии».", 1],
    ["strategies", "[data-install]", "Нажмите «Установить» и дождитесь конца.", 1],
    ["strategies", tab("overview"), "Откройте «Обзор» и проверьте статус.", 1]];
  const make = (t, c) => Object.assign(document.createElement(t), {className: c});
  const block = make("div", "zx-block"), ring = make("div", "zx-ring"), card = make("div", "zx-card");
  card.innerHTML = "<h2></h2><p></p><button data-n>Дальше</button> <button data-x>Пропустить</button>";
  document.body.append(block, ring, card);
  let i = 0, el;
  const visible = sel => [...document.querySelectorAll(sel)].find(x => {
    const r = x.getBoundingClientRect(); return x.getClientRects().length && r.right > 0 && r.left < innerWidth;
  });
  const place = () => {
    const [, sel, text, act] = steps[i];
    let found = visible(sel), hint = text;
    // в узком окне разделы спрятаны в меню: сначала показываем кнопку меню
    if (!found && sel.startsWith(".sidenav")) { found = visible("#lsBurger"); hint = "Откройте меню этой кнопкой."; }
    if (found && found !== el) found.scrollIntoView({block: "center", behavior: "instant"});
    el = found;
    card.querySelector("p").textContent = hint;
    card.querySelector("[data-n]").hidden = !!(act && el);
    ring.hidden = !el;
    const h = card.offsetHeight, w = card.offsetWidth;
    if (!el) { card.style.top = card.style.left = "12px"; return; }
    const r = el.getBoundingClientRect();
    Object.assign(ring.style, {left: r.left - 6 + "px", top: r.top - 6 + "px", width: r.width + 12 + "px", height: r.height + 12 + "px"});
    // под элементом, над ним, а если не помещается: у дальнего края экрана
    const top = r.bottom + h + 24 < innerHeight ? r.bottom + 16 : r.top - h - 16 > 8 ? r.top - h - 16
      : r.top + r.height / 2 > innerHeight / 2 ? 8 : innerHeight - h - 8;
    card.style.top = Math.max(8, top) + "px";
    card.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
  };
  const show = () => {
    const [t, , , act] = steps[i];
    if (!act) switchTab(t);
    el = null;
    block.hidden = !!act;
    card.querySelector("h2").textContent = act ? "Попробуйте сами" : "Обзор кнопок";
    place();
  };
  const next = () => ++i < steps.length ? show() : end();
  const click = e => { if (steps[i][3] && el && e.target.closest(steps[i][1])) { el = null; setTimeout(next, 400); } };
  const timer = setInterval(place, 250); // окно, масштаб и прокрутка меняются
  const end = () => { clearInterval(timer); document.removeEventListener("click", click, true); block.remove(); ring.remove(); card.remove(); localStorage.setItem("zx_help3", "1"); };
  document.addEventListener("click", click, true);
  card.querySelector("[data-n]").onclick = next; card.querySelector("[data-x]").onclick = end;
  show();
}
$("zxCheck").onclick = async () => {
  const u = await api("app_update_check"); hiddenVer = null; showUpdate(u);
  if (u.state === "idle") toast("Новой версии нет, стоит " + build, "info");
  if (u.state === "error" && !u.latest) toast(u.error, "err");
};
$("zxGame").onchange = e => api("set_option", {key: "game_filter", value: e.target.value}).then(r => toast(r.ok ? "Game Filter изменён" : "Не удалось изменить", r.ok ? "ok" : "err"));
const full = window.refresh; window.refresh = (...a) => document.hidden ? Promise.resolve() : full(...a);
$("zxHelp").onclick = help;
(async () => {
  const ready = apiGet("/api/status").catch(() => {}); let ok = false; ready.then(() => ok = true);
  if (!sessionStorage.getItem("zx_intro")) { sessionStorage.setItem("zx_intro", "1"); await intro(); }
  if (!ok) await loader(ready);
  await watch();
  const done = sessionStorage.getItem("zx_updated");
  if (done) { sessionStorage.removeItem("zx_updated"); toast("Программа обновлена до " + done, "ok"); }
  api("app_update_check").catch(() => {});
  if (!localStorage.getItem("zx_help3")) help();
})();
})();
