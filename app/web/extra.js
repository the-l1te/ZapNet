"use strict";
(() => {
const wait = ms => new Promise(r => setTimeout(r, ms));
const quint = "cubic-bezier(.22,1,.36,1)";
function screen(text) {
  const o = document.createElement("div"); o.className = "zx-full";
  o.innerHTML = '<div class="zx-logo">' + '<img src="/assets/arrow.png" alt="">'.repeat(6) + '</div><div class="zx-t"></div>';
  [...text].forEach(c => { const s = document.createElement("span"); s.textContent = c === " " ? "\u00a0" : c; o.lastChild.append(s); });
  document.body.append(o);
  return {o, logo: o.firstChild, arrows: [...o.firstChild.children], letters: [...o.lastChild.children]};
}
const close = async o => {
  const out = {duration: 900, easing: quint, fill: "forwards"};
  o.querySelector(".zx-logo").animate([{scale: 1, opacity: 1}, {scale: 1.3, opacity: 0}], out);
  o.querySelector(".zx-t").animate([{opacity: 1, translate: "0 0"}, {opacity: 0, translate: "0 24px"}], out);
  await o.animate([{opacity: 1}, {opacity: 1, offset: .25}, {opacity: 0}], {duration: 1300, easing: "ease-in-out", fill: "forwards"}).finished;
  o.remove();
};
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
  const skip = new Promise(r => s.o.onclick = r);
  const play = async () => {
  await wait(1700);
  s.logo.animate([{transform: "rotate(0)"}, {transform: "rotate(120deg)"}], {duration: 1200, easing: "cubic-bezier(.83,0,.17,1)", fill: "both"});
  await wait(600);
  s.letters.forEach((l, i) => l.animate([{opacity: 0, letterSpacing: ".6em"}, {opacity: 1, letterSpacing: ".05em"}], {duration: 600, delay: i * 70, easing: quint, fill: "both"}));
  await wait(3200);
  };
  await Promise.race([skip, play()]);
  await close(s.o);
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
    const mem = s.memory;
    $("zxMemory").textContent = mem.last ? `Обычная стратегия: ${mem.usual}. Последняя: ${mem.last}.` : "";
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
      if (!activeJob) { activeJob = {id: s.job.id, type: s.job.type, title: s.job.title, panels: jobPanels(s.job.type)}; pollJob(); }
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
  const end = () => { clearInterval(timer); document.removeEventListener("click", click, true); block.remove(); ring.remove(); card.remove(); api("tutorial_done"); };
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
fetch("/assets/changelog.md").then(r => r.text()).then(t => $("zxLog").textContent = t);
(async () => {
  const ready = apiGet("/api/status").catch(() => {}); let ok = false; ready.then(() => ok = true);
  if (!sessionStorage.getItem("zx_intro")) { sessionStorage.setItem("zx_intro", "1"); await intro(); }
  if (!ok) await loader(ready);
  await watch();
  const done = sessionStorage.getItem("zx_updated");
  if (done) { sessionStorage.removeItem("zx_updated"); toast("Программа обновлена до " + done, "ok"); }
  api("app_update_check").catch(() => {});
  if (last && !last.memory.tutorial_done) help();
})();
})();

// готовые наборы доменов для листов
(async () => {
  const sets = await (await fetch("/assets/presets.json")).json();
  const ta = document.getElementById("listEditor");
  const box = document.createElement("div");
  box.className = "zx-presets";
  document.querySelector("#panel-lists .grid-32").before(box);
  const lines = () => ta.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  const draw = () => {
    const file = (_activeList || "").split(/[\\/]/).pop();
        const have = new Set(lines());
    box.innerHTML = `<span class="small muted"><b>Готовые дополнения</b> для ${file.startsWith("list-") ? file : "list-general-user.txt"}. Нажмите, чтобы добавить или убрать. Поддомены включаются сами: roblox.com покрывает и assetdelivery.roblox.com.${!file.startsWith("list-") || file.includes("-user") ? "" : " Этот файл заменяется при обновлении zapret, надёжнее list-general-user.txt."}</span>`;
    for (const [name, domains] of Object.entries(sets)) {
      const hint = name.startsWith("CDN") ? "Затрагивает много посторонних сайтов, включайте только если без него не грузится" : domains.length + " доменов";
      const on = domains.every(d => have.has(d));
      const b = document.createElement("button");
      b.className = "btn btn--sm " + (on ? "btn--primary" : "btn--outline");
      b.title = hint;
      b.dataset.set = name;
      b.textContent = (on ? "✓ " : "+ ") + name;
      b.onclick = async () => {
        if (!(_activeList || "").split(/[\\/]/).pop().startsWith("list-")) {
          const target = _listFiles.find(f => f.name === "list-general-user.txt");
          if (!target) return toast("Сначала скачайте zapret: лист list-general-user.txt не найден", "err");
          await openList(target.path);
          return box.querySelector(`[data-set="${name}"]`).click();
        }
        // общие с другими включёнными наборами домены не удаляем
        const kept = new Set(Object.entries(sets).filter(([other, d]) => other !== name && d.every(x => have.has(x))).flatMap(([, d]) => d));
        const list = lines().filter(x => x !== "domain.example.abc" && !(on && domains.includes(x) && !kept.has(x)));
        if (!on) list.push(...domains.filter(d => !list.includes(d)));
        // пустой лист zapret считает «все домены», поэтому оставляем заглушку
        ta.value = (list.length ? list : ["domain.example.abc"]).join("\n") + "\n";
        ta.dispatchEvent(new Event("input"));
        document.getElementById("btnSaveList").click();
        draw();
      };
      box.append(b);
    }
  };
  const open = openList;
  openList = async path => { await open(path); draw(); };
  // при первом входе на вкладку сразу открываем пользовательский лист
  const render = renderListSidebar;
  let opened = false;
  const openDefault = () => {
    const target = _listFiles.find(f => f.name === "list-general-user.txt");
    if (!opened && !_activeList && target) { opened = true; openList(target.path); }
  };
  renderListSidebar = () => { render(); openDefault(); };
  draw();
  openDefault();
})();
