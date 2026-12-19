(function(){
const ROUTES = [...document.querySelectorAll('section[data-route]')].map(s => s.dataset.route);

/* ---------- syntax highlighting (small, dependency-free) ---------- */
const KW = {
  python: /\b(def|return|if|elif|else|for|in|not|and|or|import|from|as|class|try|except|raise|with|while|lambda|None|True|False|is|continue|break|pass|yield|global)\b/,
  bash: /\b(cd|pip|python|make|orchestrate|curl|git|export|for|do|done|in|echo|test|rm|cp|mkdir)\b/,
  yaml: /^$/, json: /\b(true|false|null)\b/, make: /\b(PHONY|if|test)\b/, text: /^$/,
};
function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function highlight(src, lang){
  const kw = KW[lang] || KW.text;
  const rules = [
    ['tk-c', lang==='json' ? /^$/ : /#[^\n]*/],
    ['tk-s', /"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/],
    ['tk-d', /@[\w.]+/],
    ['tk-key', lang==='yaml' ? /^[ \t-]*[\w.]+(?=:)/m : /^$/],
    ['tk-n', /\b\d+(?:\.\d+)?\b/],
    ['tk-k', kw],
  ];
  let out = '', rest = src;
  while (rest.length){
    let best = null;
    for (const [cls, re] of rules){
      if (re.source === '^$') continue;
      const m = re.exec(rest);
      if (m && m[0].length && (!best || m.index < best.i)) best = {i:m.index, s:m[0], cls};
    }
    if (!best){ out += esc(rest); break; }
    out += esc(rest.slice(0, best.i)) + `<span class="${best.cls}">${esc(best.s)}</span>`;
    rest = rest.slice(best.i + best.s.length);
  }
  return out;
}
document.querySelectorAll('figure.code').forEach(fig => {
  const pre = fig.querySelector('pre'); const raw = pre.textContent;
  pre.innerHTML = highlight(raw, fig.dataset.lang || 'text');
  const btn = fig.querySelector('figcaption button');
  btn && btn.addEventListener('click', () => { navigator.clipboard.writeText(raw); btn.textContent='Copied'; setTimeout(()=>btn.textContent='Copy',1200); });
  if (raw.split('\n').length > 22 && !fig.closest('details.file')){
    fig.classList.add('collapsed');
    const more = document.createElement('button'); more.className='more'; more.textContent='Show all ' + raw.split('\n').length + ' lines';
    more.onclick = () => { fig.classList.toggle('collapsed'); more.textContent = fig.classList.contains('collapsed') ? 'Show all ' + raw.split('\n').length + ' lines' : 'Collapse'; };
    fig.appendChild(more);
  }
});

/* ---------- table of contents per page ---------- */
document.querySelectorAll('section[data-route] .toc').forEach(toc => {
  const prose = toc.parentElement.querySelector('.prose');
  const route = toc.closest('section').dataset.route;
  prose.querySelectorAll('h2').forEach((h, i) => {
    h.id = h.id || (route.replace(/\W/g,'') + '-' + h.textContent.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,''));
    const a = document.createElement('a'); a.href = '#' + route; a.textContent = h.textContent; a.dataset.target = h.id;
    a.addEventListener('click', e => { e.preventDefault(); h.scrollIntoView({behavior:'smooth'}); });
    toc.appendChild(a);
  });
});

/* ---------- router: #/route or #/route/anchor ---------- */
function show(){
  const parts = location.hash.replace(/^#\/?/,'').split('/');
  const route = ROUTES.includes(parts[0]) ? parts[0] : '';
  document.querySelectorAll('section[data-route]').forEach(s => s.classList.toggle('active', s.dataset.route === route));
  document.querySelectorAll('nav.main a').forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#' + route && route !== ''));
  document.querySelector('nav.main').classList.remove('open');
  const t = parts[1] && document.getElementById(parts[1]);
  if (t) t.scrollIntoView(); else window.scrollTo(0, 0);
  const title = document.querySelector(`section[data-route="${route}"] h1`);
  document.title = (route ? title.textContent.trim() + ' · ' : '') + document.querySelector('meta[property="og:title"]').content;
  if (route === '') runTerminal();
}
window.addEventListener('hashchange', show);

/* scrollspy for toc */
const spy = new IntersectionObserver(es => es.forEach(e => {
  if (e.isIntersecting){ const sec = e.target.closest('section'); sec.querySelectorAll('.toc a').forEach(a => a.classList.toggle('on', a.dataset.target === e.target.id)); }
}), {rootMargin:'-80px 0px -70% 0px'});
document.querySelectorAll('.prose h2').forEach(h => spy.observe(h));

/* ---------- hero terminal: a real `make sim` run, replayed ---------- */
let termTimer = null;
function runTerminal(){
  const pre = document.getElementById('term'); if (!pre) return;
  const lines = JSON.parse(document.getElementById('term-data').textContent);
  clearInterval(termTimer); pre.innerHTML = ''; let i = 0;
  termTimer = setInterval(() => {
    if (i >= lines.length){ clearInterval(termTimer); return; }
    const l = lines[i++]; let cls = 't-dim';
    if (/PASS|OK\b/.test(l)) cls = 't-ok'; if (/FAIL|REGRESSION/.test(l)) cls = 't-bad'; if (/^\$/.test(l)) cls = 't-acc';
    pre.innerHTML += `<span class="${cls}">${esc(l)}</span>\n`;
  }, 140);
}

/* ---------- change-impact explorer ---------- */
const IMPACT = JSON.parse((document.getElementById('impact-data')||{textContent:'{}'}).textContent);
document.querySelectorAll('.coupling').forEach(grid => {
  const out = grid.nextElementSibling;
  grid.querySelectorAll('.asset').forEach(btn => btn.addEventListener('click', () => {
    const k = btn.dataset.k, d = IMPACT[k];
    grid.querySelectorAll('.asset').forEach(b => { b.classList.toggle('on', b === btn); b.classList.toggle('hit', d.couples.includes(b.dataset.k)); });
    out.innerHTML = `<b>${btn.querySelector('b').textContent}</b> changed. ${d.why}<div class="suites">${d.suites.map(s=>`<span>${s}</span>`).join('')}</div>`;
  }));
});

/* ---------- pass^k calculator ---------- */
document.querySelectorAll('.calc').forEach(c => {
  const p = c.querySelector('[name=p]'), k = c.querySelector('[name=k]'), n = c.querySelector('[name=n]');
  const bars = c.querySelector('.bars'), read = c.querySelector('.read');
  function draw(){
    const pv = p.value/100, kv = +k.value, nv = +n.value;
    c.querySelector('[for=p]').value = pv.toFixed(2); c.querySelector('[for=k]').value = kv; c.querySelector('[for=n]').value = nv;
    bars.innerHTML = '';
    for (let j=1;j<=10;j++){ const v = Math.pow(pv,j); const d = document.createElement('div'); d.style.height = (v*100)+'%'; if (j===kv) d.className='k'; d.innerHTML = `<span>${(v*100).toFixed(0)}%</span>`; bars.appendChild(d); }
    const passk = Math.pow(pv,kv), atk = 1-Math.pow(1-pv,kv);
    const perDay = nv * (1-pv);
    read.innerHTML = `Each case passes a single trial ${(pv*100).toFixed(0)}% of the time. <b>pass@${kv} = ${atk>0.9995?'≈100':(atk*100).toFixed(1)}%</b> (it worked at least once, the demo number). <b>pass^${kv} = ${(passk*100).toFixed(1)}%</b> (it worked every time, the production number). At ${nv} claims a day that is about <b>${perDay.toFixed(1)} wrong outcomes a day</b>.`;
  }
  [p,k,n].forEach(x => x.addEventListener('input', draw)); draw();
});

/* ---------- knowledge checks ---------- */
document.querySelectorAll('.quiz').forEach(qz => {
  const qs = JSON.parse(qz.querySelector('script').textContent); let i = 0, score = 0;
  function render(){
    if (i >= qs.length){ qz.innerHTML = `<div class="q">You scored ${score} of ${qs.length}.</div><div class="nav"><span></span><button>Try again</button></div>`; qz.querySelector('button').onclick=()=>{i=0;score=0;render();}; return; }
    const q = qs[i];
    qz.innerHTML = `<div class="nav" style="margin:0 0 8px"><span>KNOWLEDGE CHECK · ${i+1} / ${qs.length}</span><span></span></div><div class="q">${q.q}</div>` +
      q.o.map((o,j)=>`<button class="opt" data-j="${j}">${String.fromCharCode(65+j)}. ${o}</button>`).join('') +
      `<div class="why">${q.why}</div><div class="nav"><span></span><button class="nx" style="visibility:hidden">Next</button></div>`;
    qz.querySelectorAll('.opt').forEach(b => b.onclick = () => {
      if (qz.dataset.answered === String(i)) return; qz.dataset.answered = String(i);
      const j = +b.dataset.j; if (j === q.a) score++;
      qz.querySelectorAll('.opt').forEach((x,xi)=>{ if (xi===q.a) x.classList.add('right'); else if (xi===j) x.classList.add('wrong'); });
      qz.querySelector('.why').style.display='block'; qz.querySelector('.nx').style.visibility='visible';
    });
    qz.querySelector('.nx').onclick = () => { i++; render(); };
  }
  render();
});

show();
})();
