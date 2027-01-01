const hero = document.getElementById('shark');
const heroImg = hero.querySelector('img');
hero.addEventListener('click', () => {
  const muted = hero.getAttribute('aria-label') === 'Mute the shark';
  heroImg.src = muted ? '/img/paused.webp' : '/img/listening.webp';
  hero.setAttribute('aria-label', muted ? 'Unmute the shark' : 'Mute the shark');
});

const lock = document.getElementById('lock');
const video = document.getElementById('lock-video');
lock.addEventListener('click', () => {
  if (video.paused) {
    video.src = '/img/lock-in.mp4';
    video.play();
    lock.textContent = 'Stop the animation';
  } else {
    video.pause();
    video.removeAttribute('src');
    video.load();
    lock.textContent = 'Play the animation';
  }
});

const jaws = document.getElementById('jaws');
const again = document.getElementById('jaws-again');
const tip = document.getElementById('jaws-tip');
const boxes = [...jaws.querySelectorAll('input')];
const timers = new Map();
const crumbs = document.getElementById('crumbs');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
let chomping = false;
function count() {
  const done = boxes.filter((b) => b.checked).length;
  document.getElementById('jaws-count').textContent = `${done}/${boxes.length}`;
  return done;
}
// Chomp: three bites, a breath, then the mouth snaps shut. Times are in seconds.
const BITES = [[0.62, 9, 1], [0.98, 8, 2], [1.3, 8, 3], [1.9, 24, 4]];
const CRUMB = ['#f3edff', '#b79bf5', '#2a1260', '#5b2fb8'];
const rnd = (i) => { const s = Math.sin(i * 127.1 + 3.3) * 43758.5; return s - Math.floor(s); };
const even = (v) => Math.round(v / 2) * 2;
function drawCrumbs(c, t) {
  c.clearRect(0, 0, 300, 420);
  for (const [at, n, k] of BITES) {
    const d = t - at;
    if (d < 0 || d > 1.3) continue;
    c.globalAlpha = Math.min(1, (1.3 - d) * 3);
    for (let i = 0; i < n; i++) {
      const seed = k * 100 + i;
      const a = -Math.PI * (0.08 + 0.84 * rnd(seed));
      const v = (n > 20 ? 300 : 190) * (0.45 + 0.75 * rnd(seed + 50));
      const size = rnd(seed + 9) > 0.6 ? 8 : 4;
      c.fillStyle = CRUMB[i % 4];
      c.fillRect(even(150 + (rnd(seed + 80) - 0.5) * 150 + Math.cos(a) * v * d), even(232 + Math.sin(a) * v * d + 520 * d * d), size, size);
    }
  }
}
function chomp(box) {
  const mouth = jaws.querySelector('.jb');
  const hadFocus = document.activeElement === box;
  const open = mouth.offsetHeight;
  const keys = [[0.5, open], [0.62, 87], [0.86, 156], [0.98, 87], [1.2, 138], [1.3, 87], [1.8, 207], [1.9, 87]];
  const scale = 1.5 * Math.min(2, devicePixelRatio || 1);
  crumbs.width = 300 * scale;
  crumbs.height = 420 * scale;
  crumbs.hidden = false;
  const c = crumbs.getContext('2d');
  c.scale(scale, scale);
  chomping = true;
  tip.hidden = true;
  jaws.classList.add('chomp');
  let start = null;
  let told = false;
  function frame(now) {
    // The task has already sat there for a second, so the half-second hold is skipped.
    start ??= now - 500;
    const t = (now - start) / 1000;
    if (t < 1.9) {
      const i = Math.max(1, keys.findIndex((k) => t < k[0]));
      const [t0, h0] = keys[i - 1];
      const [t1, h1] = keys[i];
      const x = Math.min(1, Math.max(0, (t - t0) / (t1 - t0)));
      mouth.style.height = `${h0 + (h1 - h0) * x * x * (3 - 2 * x)}px`;
      jaws.classList.toggle('bit', t >= 0.6);
    } else if (!told) {
      const d = t - 1.9;
      jaws.classList.add('snap', 'full');
      const dx = d < 0.45 ? even(Math.sin(d * 70) * 13 * (1 - d / 0.45)) : 0;
      const sq = d < 0.6 ? Math.cos(d * 22) * 0.1 * Math.exp(-d * 7) : 0;
      jaws.style.transform = d < 0.6 ? `translateX(${dx}px) scale(${1 + sq}, ${1 - sq})` : '';
    }
    drawCrumbs(c, t);
    if (t >= 2.7 && !told) {
      told = true;
      finish(box, hadFocus);
    }
    if (t < 3.2) requestAnimationFrame(frame);
    else crumbs.hidden = true;
  }
  requestAnimationFrame(frame);
}
function finish(box, hadFocus) {
  chomping = false;
  jaws.classList.remove('chomp', 'bit');
  jaws.querySelector('.jb').style.height = '';
  jaws.style.transform = '';
  eat(box, hadFocus);
}
function swallow(box) {
  if (calm.matches || boxes.some((b) => b !== box && !b.parentElement.classList.contains('ate'))) eat(box);
  else {
    timers.delete(box);
    chomp(box);
  }
}
function eat(box, focused) {
  const hadFocus = focused || document.activeElement === box;
  timers.delete(box);
  box.parentElement.classList.add('ate');
  const left = boxes.filter((b) => !b.parentElement.classList.contains('ate'));
  const full = left.length === 0;
  jaws.classList.toggle('full', full);
  tip.hidden = full;
  again.hidden = !full;
  document.getElementById('jaws-say').textContent = full ? 'All done. Nothing left to eat.' : `Eaten. ${left.length} left.`;
  if (hadFocus) (left[0] || again).focus({ preventScroll: true });
}
for (const box of boxes) {
  box.addEventListener('change', () => {
    if (chomping) {
      box.checked = true;
      return;
    }
    clearTimeout(timers.get(box));
    timers.delete(box);
    if (box.checked) timers.set(box, setTimeout(swallow, 1000, box));
    count();
  });
}
function reset() {
  for (const b of boxes) {
    b.checked = false;
    b.parentElement.classList.remove('ate');
  }
  jaws.classList.remove('full', 'snap');
  tip.hidden = false;
  again.hidden = true;
  count();
}
again.addEventListener('click', () => {
  reset();
  boxes[0].focus({ preventScroll: true });
});
reset();
