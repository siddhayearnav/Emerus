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
