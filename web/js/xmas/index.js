// 圣诞季节入口：未激活时零 DOM / 零画布 / 零监听；激活后装配首屏雪夜小镇、页头与首屏以下装饰。
import { shouldEnableXmas } from "./schedule.js";
import { mountHeroScene, mountFooterScene } from "./scene.js";
import { mountHeaderAccents, mountBelowFold } from "./below.js";

export function initXmas() {
  const on = shouldEnableXmas({ hostname: location.hostname, search: location.search });
  if (!on) {
    delete document.documentElement.dataset.season;
    return false;
  }
  document.documentElement.dataset.season = "xmas";
  mountHeaderAccents();
  mountHeroScene(document.getElementById("map"));
  mountBelowFold();
  mountFooterScene();
  return true;
}
