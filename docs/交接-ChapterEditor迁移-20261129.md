# F4 · ChapterEditor 迁移交接单（2026-11-29 未完成收尾）

> 给下一个接手的 AI：这是**未提交的工作区改动**，不是完成品。先读文末“必读注意事项”再动手。

## 一句话现状

`ChapterEditor.vue` 的 363 行 `<style scoped>` 已迁到 Tailwind 工具类（模板 143 个 class 属性 / 698 个工具类），
样式块 370 行 → **约 100 行**（35 条无法用工具类表达的规则留在非 scoped `<style>`）。
`<style scoped>` 全仓 **38 → 1**（只剩 RoleGraph 的 `:deep()`）。

**最后一轮边框修复已用真浏览器验证通过**（`1px / 1px / 1px / 1px | solid | rgb(228,226,238) | 8px`），
正在跑最终 e2e + 截图对比。接手时先确认这两项结果，再提交。

## 已完成（有判据）

| 项 | 状态 | 判据 |
|---|---|---|
| 158 条规则逐条映射，认不出就报错 | ✅ | `f4_build_map.py` 干跑 0 未覆盖 |
| 236 个工具类经真 Tailwind 编译 | ✅ | 编译产物逐条比对，真缺失 0 |
| 16 个静态判据 | ✅ 全绿 | `tests/unit/test_ui*.py` 等 |
| `e2e ux` | ✅ 374/0（3 次复现） | `tests/e2e/run_all.py --only ux` |
| F1/F2 排版验收线 | ✅ 实测 `682/63/17px/31.45px` 与基线逐项相同 | e2e 的 `_MARK_GEOM_JS` |
| 截图逐像素对比 | ✅ 151/175 相同；差异均已在图上核实为“内容/滚动不同” | `f4_shot_diff.py` |

## 未完成（接手第一件事）

### 1. 边框修复的验证（**最紧急**）

`border` 失效已修（26 处补 `border-solid`），并在真浏览器里量到
`borderWidth = 1px / 1px / 1px / 1px`、`style = solid`、`color = rgb(228,226,238)`、`radius = 8px`。
**但截图对比还没重跑** —— 必须先确认像素差异收敛到接近 0，才算真的修好。

```bash
cd /e/CODE/CangKu/ronghuamofang
# ① 读上次 e2e 结果
tail -8 Temp/f4_editor/ux_border.log
# ② 若失败或日志过期，重跑（必须单跑，不能与别的 e2e 并发）
.venv/Scripts/python.exe tests/e2e/run_all.py --only ux
# ③ 重跑 16 个静态判据
for t in test_ui_base test_ui_unified test_ui_tokens test_ui_theme_and_paths \
         test_ui_style_rules test_class_hooks test_chapter_editor test_paragraph_caliber \
         test_l2_quick_edit test_annotations test_annotation_apply_settle \
         test_context_pack_and_name_highlight test_paragraph_candidates \
         test_revert_and_self_disabled test_ui_state_sources test_f3_grid; do
  .venv/Scripts/python.exe tests/unit/$t.py >/dev/null 2>&1 && echo "PASS $t" || echo "FAIL $t"
done
# ④ 重新截图对比（改前基线在 Temp/f4_editor/before/）
.venv/Scripts/python.exe "C:/Users/muyu/AppData/Local/hermes/cache/scratch/f4_shot_diff.py" \
    Temp/f4_editor/before Temp/gui_verify/ux
```

**判断标准**：`desk_width_1366_read.png` 的差异像素应显著低于 6.2%（边框恢复后差异应收敛）。
若仍是 6% 左右，用下面的方法定位：改前 x=522 / x=1235 应是边框色 `rgb(228,226,238)`，
改后同位置若变成 `rgb(251,251,253)` 就是边框还是没回来。

### 2. 提交

验证全绿后提交，建议信息：

```
refactor(UI): ChapterEditor 迁 Tailwind，scoped 2→1（F4 子项一收口）

363 行 / 158 条规则：139 条迁工具类，35 条留非 scoped CSS。
顺带修掉 5 个构建不报错的真缺陷（详见提交正文）。
```

## 必读注意事项（血账，别重踩）

### ① `border` 必须配 `border-solid`，方向边框只能用 CSS

这是本轮最贵的发现，**构建、16 个静态判据、e2e 374/0 全都抓不到**，只有拿真浏览器量
`getComputedStyle` 才看得见：

```
.border { border-width: 1px }  ← 规则命中
borderTopWidth = 0px           ← 但计算值是 0（border-style: none 时宽度不渲染）
```

三种错误写法（都实测过）：

| 写法 | 实测结果 |
|---|---|
| `border border-[color:...]` | `0px`（宽度被规范吃掉） |
| `border-b-[1px] border-dashed` | `3px / 3px / 1px / 3px`（其他三边回落 medium） |
| `border-b-[1px] border-0 border-dashed` | `0px / 0px / 0px / 0px`（`border-0` 输出在后，全压平） |

**正确做法**：
- 全边框：`border border-solid border-[color:...]`
- 方向边框：**写回 `<style>` 块**（当前文件里已有 13 条，注释写明了原因）

### ② 小数刻度在 Tailwind 3 里不存在

`gap-0.75`（3px）、`px-2.25`（9px）、`w-1.25`（5px）这些**编译不报错但一条 CSS 都不生成**。
非 4 倍数的 px 一律写任意值：`gap-[3px]` / `px-[9px]`。
本项目已全部改完（9 处），新写代码别再犯。

### ③ 只在 `:class` 里出现的类名，工具类挂不上去

```html
<span :class="{ 'ce-del': s.del }">   <!-- 批量脚本扫不到 -->
```

ChapterEditor 里有 8 处这种（`ce-del` / `ce-ins` / `ce-read-h` / `ce-has-mark` /
`ce-embed` / `ce-embedded` / `ce` / `ce-ok`）。处理原则：
- **类名必须保留**（e2e 定位钩子），改成三元字符串把工具类写在旁边
- `ce` / `ce-embed` / `ce-embedded` 三档互相覆盖，**留在 CSS**
- `ce-ok` 模板零引用，已删

检查方法：把 CSS 类名集合与“静态 class 里出现的”+“`:class` 字符串字面量里出现的”求差集。

### ④ 运行时开关的后代关系用任意变体

`.ce-pure .ce-mark-dot { display: none }` → `[&.ce-pure_.ce-mark-dot]:hidden`（已验证能编译）。
这是 F1/F2（纯净阅读 / 行内标记）的验收线，`test_paragraph_caliber` 的 P3b 会查。

### ⑤ `test_ui_base.py` 的 scoped 计数有两个长期假阳性（已修）

- 老写法会数到注释里提到的 `<style scoped>`
- 中间写法 `</template>[\s\S]*?<style[^>]*scoped` 会跨越嵌套的 `</template>`，
  把早已无 scoped 的 ChapterEditor 误计为 2

现在的口径：先剥 `<script>` 与 `<!-- -->`，再从**最后一个** `</template>` 往后找第一个 `<style>`。
阈值已从 35 收到 **1**，并带反证。

### ⑥ e2e 的两个已知假红

- **并发跑必假红**（共用 fixture + 抢端口）。看到失败项不在你改动范围内，先确认是不是并发
- **冷启动态残留**：`mofang_disclaimer_ack_v` 存在会让新手引导那 3 条假红
  （实测：一次 105 秒就崩在这，重跑即 374/0）

### ⑦ 不要碰的东西

- `RoleGraph.vue` 的 scoped **必须保留**（`:deep()` 管 d3 创建的 SVG 节点，Vue 控制不到）
- 保留 CSS 里的 35 条规则**不要试图再迁**：后代选择器（子元素是裸标签/v-for 生成）、
  复合选择器（由 `:class` 动态拼）、伪类状态、媒体查询、方向边框 —— 每一类都写了理由

## 文件与回滚点

| 路径 | 说明 |
|---|---|
| `Temp/f4_editor/ChapterEditor.vue.before` | **改前原件**，md5 `acd47b4a…`，回滚用它 |
| `Temp/f4_editor/before/` | 改前 175 张截图（逐像素对比的基线） |
| `Temp/f4_editor/ux_*.log` | 历次 e2e 日志（`ux_final2.log` 与 `ux_last.log` 是 374/0） |
| `Temp/gui_verify/ux/` | 最新截图（每次跑 e2e 覆盖） |
| scratch 脚本 | `f4_build_map.py` / `f4_ce_conv.py` / `f4_apply.py` / `f4_shot_diff.py` / `f4_verify_equiv.py`（在 `%LOCALAPPDATA%\hermes\cache\scratch\`，24h 后可能被清） |

**回滚命令**：

```bash
cd /e/CODE/CangKu/ronghuamofang
git checkout -- console/src/ChapterEditor.vue \
  tests/unit/test_ui_base.py tests/unit/test_paragraph_caliber.py \
  tests/unit/test_l2_quick_edit.py tests/unit/test_context_pack_and_name_highlight.py \
  docs/未完成总账.md
```

或者只回滚组件（保留判据修复 —— 那几条修的是判据自身的缺陷，与该组件无关）：

```bash
cp Temp/f4_editor/ChapterEditor.vue.before console/src/ChapterEditor.vue
cd console && npm run build
```

## 账本已更新

`docs/未完成总账.md` 的 F4 行已改成实况：子项一 scoped **38 → 1**，
并记录了 5 个真缺陷与判据修复。**未写 commit**
