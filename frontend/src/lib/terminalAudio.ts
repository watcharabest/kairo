export const TERMINAL_AUDIO_STORAGE_KEY = "kairo_terminal_audio";

let audioEnabled = false;
let audioCtx: AudioContext | null = null;
let lastPulseAt = 0;

function getAudioContextConstructor(): typeof AudioContext | null {
  if (typeof window === "undefined") {
    return null;
  }
  const win = window as unknown as {
    AudioContext?: typeof AudioContext;
    webkitAudioContext?: typeof AudioContext;
  };
  return win.AudioContext ?? win.webkitAudioContext ?? null;
}

export function readTerminalAudioPreference(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    return window.localStorage.getItem(TERMINAL_AUDIO_STORAGE_KEY) === "on";
  } catch {
    return false;
  }
}

export function writeTerminalAudioPreference(enabled: boolean): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(
      TERMINAL_AUDIO_STORAGE_KEY,
      enabled ? "on" : "off",
    );
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
}

export function setTerminalAudioEnabled(enabled: boolean): void {
  audioEnabled = enabled;
}

export function getOrCreateAudioContext(
  allowWhileDisabled = false,
): AudioContext | null {
  if (typeof window === "undefined") {
    return null;
  }
  if (!audioEnabled && !allowWhileDisabled) {
    return null;
  }
  try {
    if (!audioCtx) {
      const AudioCtx = getAudioContextConstructor();
      if (!AudioCtx) {
        return null;
      }
      audioCtx = new AudioCtx();
    }
    if (audioCtx.state === "suspended") {
      void audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  } catch {
    return null;
  }
}

export function unlockTerminalAudio(): void {
  const ctx = getOrCreateAudioContext(true);
  if (!ctx) {
    return;
  }
  try {
    if (ctx.state === "suspended") {
      void ctx.resume().catch(() => {});
    }
  } catch {
    // Ignore autoplay-policy errors.
  }
}

export function playClick(force = false): void {
  if (!audioEnabled && !force) {
    return;
  }
  const ctx = getOrCreateAudioContext(force);
  if (!ctx) {
    return;
  }
  try {
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(1350, now);
    osc.frequency.exponentialRampToValueAtTime(900, now + 0.018);

    gain.gain.setValueAtTime(0.032, now);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.018);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.02);
  } catch {
    // Ignore Web Audio errors.
  }
}

export function playPulse(): void {
  if (!audioEnabled) {
    return;
  }
  const nowMs = Date.now();
  if (nowMs - lastPulseAt < 1800) {
    return;
  }
  lastPulseAt = nowMs;

  const ctx = getOrCreateAudioContext();
  if (!ctx) {
    return;
  }
  try {
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(680, now);

    gain.gain.setValueAtTime(0.018, now);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.028);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.03);
  } catch {
    // Ignore Web Audio errors.
  }
}

export function playStep(): void {
  if (!audioEnabled) {
    return;
  }
  const ctx = getOrCreateAudioContext();
  if (!ctx) {
    return;
  }
  try {
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, now);

    gain.gain.setValueAtTime(0.038, now);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.065);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.07);
  } catch {
    // Ignore Web Audio errors.
  }
}

export function playAlert(): void {
  if (!audioEnabled) {
    return;
  }
  const ctx = getOrCreateAudioContext();
  if (!ctx) {
    return;
  }
  try {
    const now = ctx.currentTime;

    const osc1 = ctx.createOscillator();
    const gain1 = ctx.createGain();
    osc1.type = "sine";
    osc1.frequency.setValueAtTime(740, now);
    gain1.gain.setValueAtTime(0.042, now);
    gain1.gain.exponentialRampToValueAtTime(0.0001, now + 0.085);
    osc1.connect(gain1);
    gain1.connect(ctx.destination);
    osc1.start(now);
    osc1.stop(now + 0.09);

    const osc2 = ctx.createOscillator();
    const gain2 = ctx.createGain();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(1046, now + 0.08);
    gain2.gain.setValueAtTime(0.0001, now);
    gain2.gain.setValueAtTime(0.042, now + 0.08);
    gain2.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);
    osc2.connect(gain2);
    gain2.connect(ctx.destination);
    osc2.start(now + 0.08);
    osc2.stop(now + 0.19);
  } catch {
    // Ignore Web Audio errors.
  }
}
