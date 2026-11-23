// 「读给我听」：用浏览器自带语音读一句话和五件大事。没有中文语音就不显示按钮。
export function initSpeak(btn, getEdition) {
  const synth = window.speechSynthesis;
  if (!synth || !window.SpeechSynthesisUtterance) return null;

  let voice = null;
  let speaking = false;

  function pickVoice() {
    const voices = synth.getVoices?.() || [];
    voice = voices.find((v) => /^zh[-_]?(CN|Hans)/i.test(v.lang))
      || voices.find((v) => /^zh/i.test(v.lang))
      || null;
    btn.hidden = !voice || !getEdition();
  }

  function setState(on) {
    speaking = on;
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.textContent = on ? "⏹ 停止朗读" : "🔊 读给我听";
  }

  function buildText(ed) {
    const byId = new Map((ed.stories || []).map((s) => [s.id, s]));
    const top = (ed.top || []).map((id) => byId.get(id)).filter(Boolean).slice(0, 5);
    const parts = [];
    if (ed.headline) parts.push(ed.headline);
    const ord = ["第一件", "第二件", "第三件", "第四件", "第五件"];
    top.forEach((s, i) => parts.push(`${ord[i]}，${s.title}。${s.brief || ""}`));
    if (!top.length) parts.push(`今天一共有 ${(ed.stories || []).length} 件事。`);
    return parts.join(" ");
  }

  pickVoice();
  synth.addEventListener?.("voiceschanged", pickVoice);
  // 有的浏览器一开始拿不到语音列表，稍后再看两次
  setTimeout(pickVoice, 600);
  setTimeout(pickVoice, 2000);

  btn.addEventListener("click", () => {
    if (speaking) {
      synth.cancel();
      setState(false);
      return;
    }
    const ed = getEdition();
    if (!ed) return;
    const text = buildText(ed);
    if (!text) return;
    synth.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "zh-CN";
    if (voice) u.voice = voice;
    u.rate = 0.95;
    u.onend = () => setState(false);
    u.onerror = () => setState(false);
    setState(true);
    synth.speak(u);
  });

  return { stop: () => { synth.cancel(); setState(false); }, refresh: pickVoice };
}
