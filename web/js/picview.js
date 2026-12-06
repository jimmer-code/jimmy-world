// 详情大图点击放大：原生 <dialog> 全屏看高清配图，先显示已加载的小图再换 1280 宽原图；点任意处或 Esc 关闭。
export function initPicView({ getEl }) {
  const dialog = getEl("picModal"); const img = getEl("picModalImg"); const cr = getEl("picModalCr");
  if (!dialog || !img || !cr) return;
  let want = "";
  document.addEventListener("click", (e) => { const btn = e.target.closest('[data-act="zoom-pic"]'); if (!btn) return;
    const thumb = btn.querySelector("img"); want = btn.dataset.full;
    img.src = thumb?.currentSrc || want; img.alt = thumb?.alt || ""; cr.textContent = `图 · ${btn.dataset.credit || ""}`;
    const full = new Image(); full.onload = () => { if (full.src.endsWith(want)) img.src = full.src; }; full.src = want;
    if (!dialog.open) dialog.showModal();
  });
  dialog.addEventListener("click", (e) => { if (!e.target.closest("form")) dialog.close(); });
}
