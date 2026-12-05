# 评审台设计与交互预览

| 入口 | 可以查看的内容 |
| --- | --- |
| [线框图](wireframes.svg) | 在浏览器中查看五张线框图，涵盖桌面样片、判断后的反馈、相册勾选、方裁和 390 像素移动布局。可缩放、打印或另存为 SVG。 |
| [Penpot 原型](review-desk.penpot) | 可编辑的原生 `.penpot` 文件，包含「交互原型」「线框图」「移动端」三页。交互页有浅色与深色两组画板。 |
| [本地组件预览](preview.py) | 12 个可重播的状态。示例使用项目实际的 HTML、CSS、JavaScript 和本地保存接口。 |
| [Storybook 故事](review.stories.js) | 同样的 12 个状态，可从 Controls 调整状态、主题和视口。 |

## 用 Penpot 查看与导出

1. 在本地 Penpot 项目面板中选择 **Import a file**，选中 `design/review-desk.penpot`，再点 **Continue**。看到导入成功后点 **Accept**。
2. 打开文件的「交互原型」页，在演示模式选择「从样片评审开始」。点「搜索」可以在合成搜索结果中直接打开样片。先点 **2 有些像**。原型显示下一张样片，并给出属于上一张的保存反馈。可以继续判断，也可以点 **补充原因 → 显老**。连续两次点 **撤销** 可依次回到已记录偏好和初始状态。
3. 点 **维度、详情、队列、筛选与设置** 打开对应面板。设置中的 **深色** 切换到深色工作台。点 **原图相册**，分别点 **选用方裁、选用原图**，再点同一项可取消。试用 **折叠此图 → 撤销** 或 **调整方裁 → 右下角手柄 → 保存方裁**。
4. 返回项目面板，右击文件，选择 **Download Penpot file (.penpot)**，可将编辑后的画板与交互一起导出。仓库内的 `wireframes.svg` 也可直接交付给只需查看布局的读者。

Penpot 的方裁通过点击框、手柄或滑杆切换到预设的调整状态。需要连续拖动、键盘微调或精确坐标时，打开下面的本地预览。移动端页面在 Penpot 中展示静态布局，本地预览提供完整的窄屏操作。

## 启动本地预览

从仓库根目录运行以下命令。预览使用独立的 Python 环境，Pillow 用于相册图片的缩放与导出。

```sh
python3 -m venv design/.venv
design/.venv/bin/python -m pip install -r design/requirements.txt
design/.venv/bin/python design/preview.py
```

打开 [组件预览](http://127.0.0.1:8769/design/)。选择待评、偏好反馈、补充原因、维度评分、详情、队列、筛选与设置、空筛选、原图和方裁、双选、折叠或手动方裁。可直接操作预览中的控件，也可选择「新窗口体验」连续评审。切换状态或重播会重置这次演示的评审和相册选择。在同一服务中打开的窗口共享这份演示数据。切换外观或视口宽度会保留当前状态。

每次启动都会在临时目录建立专用的项目、图库和 SQLite 数据库。三张 JPEG 描绘同一位虚构成年角色，由图像生成模型为此演示生成。图库的初始方裁坐标来自固定样例，预览中的拖动、选择、保存、撤销和训练图片导出会调用项目的实际处理逻辑。停止服务即可清理临时目录。`--port 端口号` 可用于单独运行组件预览。

## 启动或导出 Storybook

先把上面的组件预览保持运行在 `127.0.0.1:8769`。另开一个终端，使用 Node.js 22.12 或更新版本运行以下命令。所有 npm 依赖均安装在 `design/` 下。

```sh
cd design
npm ci --no-audit --no-fund
npm run storybook
```

打开 [Storybook](http://127.0.0.1:6006/)。从「评审台 / 交互状态」选故事，通过 Controls 切换浅色、深色和窄屏。Storybook 在本地 iframe 中运行组件预览。

要导出静态 Storybook，停止占用 6006 端口的开发服务器，从 `design/` 运行以下命令。

```sh
npm run build-storybook
python3 -m http.server 6006 --bind 127.0.0.1 --directory storybook-static
```

静态输出在 `design/storybook-static/`，可按需生成。交互故事仍使用 8769 端口上的演示服务。独立传递设计原型时可直接发送 `.penpot` 文件，其中包含全部演示图片、图层与交互。

## 重建和验证

以下两条命令只使用 Python 标准库。构建器直接从 `web/ui.css` 读取项目的浅色与深色令牌。检查会重建产物、逐字节比较结果，验证 ZIP、媒体内容、父子关系、起始画板、热点目标和可达性。

```sh
python3 design/build_design.py
python3 design/check_design.py
```

浏览器验证使用可选的 Python Playwright。先按前文启动演示服务和 Storybook，然后从仓库根目录运行以下命令。已有 Chrome 时可用 `--browser` 指定可执行文件路径。

```sh
design/.venv/bin/python -m pip install playwright
design/.venv/bin/python -m playwright install chromium
design/.venv/bin/python design/check_design.py \
  --gallery http://127.0.0.1:8769 --storybook http://127.0.0.1:6006
```

对于已经导入的本地 Penpot，可将演示模式的首屏 URL 传给 `--penpot-viewer`，将一次性测试账号的 Playwright 登录状态文件传给 `--storage-state`。将 Penpot 重新导出的文件传给 `--roundtrip`，可检查画板、素材及连线是否保留。测试账号与登录状态只保存在本地临时目录。

实际验证使用 Penpot **2.19.5** 的前端、后端、PostgreSQL 和 Redis，在回环地址导入文件并运行演示。检查覆盖 84 张可达交互画板、600 条点击连线、图库内嵌图片和原生 `.penpot` 的再导出。浏览器额外覆盖已保存偏好、两个操作的独立撤销、明暗切换、方裁连续移动和缩放、保存、390 像素参考切换及原型下载。Storybook 开发服务器与静态导出的故事都已打开，并已在故事内保存可选原因。

## 设计与格式依据

UI UX Pro Max 的 **Minimalism & Swiss Style** 指导了中性底色、图像优先和单一主强调色。样片与原图按原始比例完整显示，方裁单独标识。中文控件沿用项目的平台字体。Penpot 的可编辑文字使用带中文回退的字体。两套主题、按钮、焦点和减少动态效果均可在生产页面的组件预览中操作。[共享样式](../web/ui.css) · [样片样式](../web/style.css) · [相册样式](../web/albums.css)

原型使用 Penpot 的 binfile v3 ZIP 容器，`manifest.json` 的格式版本为 1。每张画板、文字、图片填充和热点均为独立 shape。点击使用原生 `navigate`、`open-overlay` 和 `close-overlay`。以下为验证时使用的官方源码和测试文件。

- [v3 导入、导出和校验](https://github.com/penpot/penpot/blob/2.19.5/backend/src/app/binfile/v3.clj)
- [画板与图层 schema](https://github.com/penpot/penpot/blob/2.19.5/common/src/app/common/types/shape.cljc) · [页面与演示起点](https://github.com/penpot/penpot/blob/2.19.5/common/src/app/common/types/page.cljc)
- [交互事件、动作与目的画板](https://github.com/penpot/penpot/blob/2.19.5/common/src/app/common/types/shape/interactions.cljc) · [官方 v3 测试文件](https://github.com/penpot/penpot/blob/2.19.5/backend/test/backend_tests/test_files/svg-attrs-camel-case.penpot)
