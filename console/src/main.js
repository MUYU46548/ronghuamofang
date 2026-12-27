import { createApp } from "vue";
import App from "./App.vue";
import "./style.css";

const SHOWROOM_RE = /^#\/showroom(\/|$)/;

if (import.meta.env.DEV && SHOWROOM_RE.test(window.location.hash || "")) {
  // 样板房只在开发模式可见：直接开 #/showroom/... 时挂样板房，不挂旧 App。
  // 生产构建里 import.meta.env.DEV 恒为 false，整个分支与动态分包被 Rollup 删掉。
  import("./showroom/mountShowroom.js").then((m) => m.mountShowroom());
} else {
  createApp(App).mount("#app");
}

if (import.meta.env.DEV) {
  // 开发模式下手改地址栏回样板房 / 出样板房：整页重挂（旧 App 初始化带接口调用，
  // 不在这里硬拆）。只影响开发构建。
  window.addEventListener("hashchange", () => {
    const inShowroom = SHOWROOM_RE.test(window.location.hash || "");
    const shellMounted = !!document.querySelector("[data-showroom-shell]");
    if (inShowroom !== shellMounted) window.location.reload();
  });
}
