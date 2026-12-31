/** The ones that are used most, with a name to search for. The first ones are offered at once. */
export const KNOWN: readonly (readonly [string, string])[] = [
  ['eyes', '👀'], ['white check mark', '✅'], ['+1', '👍'], ['tada', '🎉'], ['thinking face', '🤔'],
  ['-1', '👎'], ['raised hands', '🙌'], ['heart', '❤️'], ['fire', '🔥'], ['rocket', '🚀'],
  ['question', '❓'], ['exclamation', '❗'], ['warning', '⚠️'], ['x', '❌'], ['no entry', '⛔'],
  ['hourglass', '⏳'], ['construction', '🚧'], ['bug', '🐛'], ['wrench', '🔧'], ['hammer', '🔨'],
  ['memo', '📝'], ['books', '📚'], ['mag', '🔍'], ['bulb', '💡'], ['pushpin', '📌'],
  ['link', '🔗'], ['lock', '🔒'], ['test tube', '🧪'], ['package', '📦'], ['sparkles', '✨'],
  ['coffee', '☕'], ['wave', '👋'], ['pray', '🙏'], ['clap', '👏'], ['muscle', '💪'],
  ['ok hand', '👌'], ['joy', '😂'], ['smile', '😄'], ['sweat smile', '😅'], ['sob', '😭'],
  ['upside down face', '🙃'], ['saluting face', '🫡'], ['100', '💯'], ['heavy plus sign', '➕'], ['repeat', '🔁'],
  ['stop sign', '🛑'], ['speech balloon', '💬'], ['zzz', '💤'], ['grin', '😁'], ['grinning', '😀'],
  ['blush', '😊'], ['wink', '😉'], ['heart eyes', '😍'], ['sunglasses', '😎'], ['rofl', '🤣'],
  ['slightly smiling face', '🙂'], ['neutral face', '😐'], ['confused', '😕'], ['worried', '😟'], ['cry', '😢'],
  ['scream', '😱'], ['exploding head', '🤯'], ['face with monocle', '🧐'], ['nerd face', '🤓'], ['partying face', '🥳'],
  ['hugs', '🤗'], ['shrug', '🤷'], ['facepalm', '🤦'], ['point up', '👆'], ['point down', '👇'],
  ['point left', '👈'], ['point right', '👉'], ['v', '✌️'], ['handshake', '🤝'], ['crossed fingers', '🤞'],
  ['raised hand', '✋'], ['broken heart', '💔'], ['blue heart', '💙'], ['green heart', '💚'], ['star', '⭐'],
  ['zap', '⚡'], ['boom', '💥'], ['bell', '🔔'], ['calendar', '📅'], ['chart with upwards trend', '📈'],
  ['chart with downwards trend', '📉'], ['clipboard', '📋'], ['file folder', '📁'], ['inbox tray', '📥'], ['outbox tray', '📤'],
  ['key', '🔑'], ['shield', '🛡️'], ['gear', '⚙️'], ['robot', '🤖'], ['computer', '💻'],
  ['stopwatch', '⏱️'], ['checkered flag', '🏁'], ['trophy', '🏆'], ['gift', '🎁'], ['pizza', '🍕'],
  ['beer', '🍺'], ['seedling', '🌱'], ['snowflake', '❄️'], ['rainbow', '🌈'], ['turtle', '🐢'],
  ['rabbit', '🐇'], ['see no evil', '🙈'], ['skull', '💀'], ['ghost', '👻'], ['ship', '🚢'],
  ['recycle', '♻️'], ['arrow up', '⬆️'], ['arrow down', '⬇️'], ['information source', 'ℹ️'],
]

const known = new Set(KNOWN.map(([, emoji]) => emoji.replace('\uFE0F', '')))

/** All others that are one character: without the letters of flags and the colours of skin. */
export const OTHERS: readonly string[] = Array.from({ length: 0x1FB00 - 0x2300 }, (_, i) => String.fromCodePoint(0x2300 + i))
  .filter(one => /^\p{Emoji_Presentation}$/u.test(one) && !/^[\p{Regional_Indicator}\p{Emoji_Modifier}]$/u.test(one) && !known.has(one))

const ONE = new RegExp('^\\p{RGI_Emoji}$', 'v') // also those of several characters, such as 👩‍💻

/** What was typed or pasted, when it's one emoji. */
export function emojiIn(text: string): string | null {
  return ONE.test(text.trim()) ? text.trim() : null
}
