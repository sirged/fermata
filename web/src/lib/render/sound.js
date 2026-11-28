// Fetching the sound a renderer plays with (view.js, excerpt.js).

// Generous, as pitch-playback.js's: a stalled fetch must end, or Play stays dead.
const SOUNDFONT_TIMEOUT_MS = 45_000;

/** Resolves once `api` can play; a failed wait is forgotten. `start` runs before
 * the failure event is read, since it may create the player. */
export function soundLoader(api, start) {
  let pending = null;
  return function loadSound() {
    if (api.isReadyForPlayback) return Promise.resolve();
    if (!pending) {
      pending = new Promise((resolve, reject) => {
        const offs = [];
        const settle = (error) => {
          clearTimeout(timer);
          offs.forEach((off) => typeof off === "function" && off());
          if (!error) return resolve();
          pending = null;
          reject(error);
        };
        const failed = () => settle(new Error("the sound didn't load"));
        const timer = setTimeout(failed, SOUNDFONT_TIMEOUT_MS);
        offs.push(api.playerReady.on(() => settle()));
        start();
        offs.push(api.player?.soundFontLoadFailed?.on(failed));
      });
    }
    return pending;
  };
}
