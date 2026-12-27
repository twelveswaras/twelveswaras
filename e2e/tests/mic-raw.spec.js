// The microphone is opened raw: no echo cancelling, noise removal or auto volume. Those are made for
// calls and treat a held drone and long notes as noise. On a real iPhone (27 Dec 2026, a 10-excerpt
// replay test) the default call processing cut out about 7% of the music, and up to 22% of one excerpt;
// with them off, nothing was cut. Both places that record (listening on the home page, recording a
// contribution) must ask for the same raw microphone.
const { test, expect } = require('@playwright/test');
const { stubApi, FAKE_MIC } = require('./helpers');

test.use(FAKE_MIC);

// Note what the page asks getUserMedia for, and what the browser says it applied, then let it carry on.
async function watchMic(page) {
  await page.addInitScript(() => {
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    window.__mic = [];
    navigator.mediaDevices.getUserMedia = async (c) => {
      const s = await real(c);
      window.__mic.push({ asked: c, applied: s.getAudioTracks()[0].getSettings() });
      return s;
    };
  });
}

const RAW = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };

for (const where of [
  { name: 'listening on the home page', path: '/', start: '#rec-orb' },
  { name: 'recording a contribution', path: '/contribute/', start: '#cx-rec' },
]) {
  test(`${where.name} opens the microphone raw`, async ({ page }) => {
    await stubApi(page);
    await watchMic(page);
    await page.goto(where.path);
    await page.locator(where.start).click();
    await expect.poll(() => page.evaluate(() => window.__mic.length)).toBe(1);
    const [{ asked, applied }] = await page.evaluate(() => window.__mic);
    expect(asked.audio).toMatchObject(RAW);
    expect(applied).toMatchObject(RAW);
  });
}
