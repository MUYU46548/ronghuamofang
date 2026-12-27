/**
 * 样板房主题清单（2026-12-27）。
 *
 * 只登记墨坊已有的 10 套主题（亮 6 + 暗 4），不新增主题、不改主题配色。
 * 与 App.vue 的 THEMES / DARK_THEMES 逐项一致（tests/unit/test_showroom.py 会比对）。
 * 样板房用自己的 localStorage 键，不碰正式界面的 mofang_theme。
 */
import { ref } from "vue";

export const THEMES = [
  { id: "purple", name: "雾灰紫", mode: "亮" },
  { id: "dark", name: "暗夜紫", mode: "暗" },
  { id: "night-blue", name: "暗夜蓝", mode: "暗" },
  { id: "night-green", name: "暗夜绿", mode: "暗" },
  { id: "night-warm", name: "暗夜暖", mode: "暗" },
  { id: "pink", name: "樱粉", mode: "亮" },
  { id: "blue", name: "天蓝", mode: "亮" },
  { id: "green", name: "翠绿", mode: "亮" },
  { id: "orange", name: "暖橙", mode: "亮" },
  { id: "gray", name: "灰白", mode: "亮" },
];

export const DARK_THEMES = ["dark", "night-blue", "night-green", "night-warm"];
export const THEME_KEY = "mofang_showroom_theme";

export function isKnownTheme(id) {
  return THEMES.some((t) => t.id === id);
}

function initialTheme() {
  try {
    const saved = window.localStorage.getItem(THEME_KEY);
    if (isKnownTheme(saved)) return saved;
  } catch (e) {
    /* 隐私模式 / 禁用 localStorage：回落到默认 */
  }
  return "purple";
}

export const showroomTheme = ref(initialTheme());

/** 把主题写到 <html>（与 App.vue 的 setTheme 同一写法），Teleport 到 body 的弹窗也能继承。 */
export function setShowroomTheme(id) {
  if (!isKnownTheme(id)) return;
  showroomTheme.value = id;
  try {
    window.localStorage.setItem(THEME_KEY, id);
  } catch (e) {
    /* 非关键记忆 */
  }
  document.documentElement.className =
    `theme-${id}` + (DARK_THEMES.includes(id) ? " is-dark" : "");
}

/** 模块加载即应用当前主题（默认雾灰紫；只影响样板房自己的页面）。 */
setShowroomTheme(showroomTheme.value);
