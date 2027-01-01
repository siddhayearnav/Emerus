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
function count() {
  const done = boxes.filter((b) => b.checked).length;
  document.getElementById('jaws-count').textContent = `${done}/${boxes.length}`;
  return done;
}
function eat(box) {
  const hadFocus = document.activeElement === box;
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
    clearTimeout(timers.get(box));
    timers.delete(box);
    if (box.checked) timers.set(box, setTimeout(eat, 1000, box));
    count();
  });
}
function reset() {
  for (const b of boxes) {
    b.checked = false;
    b.parentElement.classList.remove('ate');
  }
  jaws.classList.remove('full');
  tip.hidden = false;
  again.hidden = true;
  count();
}
again.addEventListener('click', () => {
  reset();
  boxes[0].focus({ preventScroll: true });
});
reset();
