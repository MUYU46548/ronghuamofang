/**
 * 样板房入口（仅开发模式由 main.js 动态引入；生产构建不包含本模块）。
 * 一屏只挂 ShowroomShell；地址解析与六块切换都在壳里。
 */
import { createApp } from "vue";
import ShowroomShell from "./ShowroomShell.vue";
import "./showroom.css";

export function mountShowroom() {
  createApp(ShowroomShell).mount("#app");
}
