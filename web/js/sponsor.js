// 「请作者喝杯咖啡」赞赏弹层：支付宝收款码懒加载与 Safari light-dismiss 回退。
import { bindLightDismissFallback } from "./dialog.js";

const ALIPAY = { src: "img/qr-alipay.jpg", file: "今日世界-支付宝收款码.jpg" };

export function initSponsor({ getEl }) { const btn = getEl("sponsorBtn");
  const dialog = getEl("sponsorModal"); const qr = getEl("sponsorQr");
  const download = getEl("sponsorDownload"); if (!dialog || !qr || !download) return;

  let loaded = false; download.href = ALIPAY.src;
  download.setAttribute("download", ALIPAY.file);

  function open() {
    if (!loaded) { qr.src = ALIPAY.src;
      loaded = true;
    }
    if (!dialog.open) dialog.showModal();
  }

  btn?.addEventListener("click", open);
  document.addEventListener("click", (e) => { if (e.target.closest('[data-act="open-sponsor"]')) open();
  });

  bindLightDismissFallback(dialog); dialog.addEventListener("close", () => { dialog.returnValue = ""; });
}
