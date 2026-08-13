/**
 * Spanish audio via the browser's own speech synthesis. No files to ship, no
 * network at runtime, and the built-in Spanish voices are perfectly good.
 */

let voice: SpeechSynthesisVoice | null = null;

function pickVoice(): SpeechSynthesisVoice | null {
  const voices = speechSynthesis.getVoices();
  if (!voices.length) return null;
  // Prefer a local voice: remote ones need network, which defeats the point.
  const spanish = voices.filter((v) => v.lang.toLowerCase().startsWith("es"));
  return spanish.find((v) => v.localService) ?? spanish[0] ?? null;
}

export function initAudio(): void {
  voice = pickVoice();
  // Voice list often populates asynchronously on first load.
  speechSynthesis.addEventListener("voiceschanged", () => {
    voice = pickVoice();
  });
}

export function canSpeak(): boolean {
  return typeof speechSynthesis !== "undefined";
}

export function speak(text: string): void {
  if (!canSpeak()) return;
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = voice?.lang ?? "es-ES";
  if (voice) utterance.voice = voice;
  utterance.rate = 0.95;
  speechSynthesis.speak(utterance);
}
