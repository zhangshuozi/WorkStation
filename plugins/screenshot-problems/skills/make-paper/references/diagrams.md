# 每道新题的原理配图

所有新题在完成题面、测试数据和文字题解后都必须生成并嵌入至少一张原理图。算法、状态流转、数据结构、设计模式、Agent 和工程架构均适用。题面需要示意时另做题面图，不能抵扣题解图。选择题合卷若一个 PID 包含多道新题，按各题分别画图并用 anchor 定位各自的解析。已有题的单项维护不顺带改图。沿用原有授权、隐藏和公开流程。

## 画面验收标准

- 固定 1680 × 945 横版，先 PNG 后 WebP。纸底 #FBF8F1，极淡米灰圆点，深炭黑 #222222 细线。手绘圆角轮廓和箭头有轻微起伏。只用 #DCEEFF 天蓝、#DFF6E8 薄荷、#FFE8D6 杏桃、#FCE4EC 樱花粉、#FFF1B8 奶油黄填色。留白充分，禁止暗底、重投影和渐变。
- 顶部一句中文原理标题居中，左右各三条金色短射线，下方 #F5A89A 珊瑚粉手绘下划线。中部依据真实样例或执行流画窗口、状态、分支对照、节点指针或组件间调用，只放关键数值和短词。中文用清晰高对比手写体或圆润无衬线，英文变量和函数名用等宽字体。底部 #FFF1B8 圆角横幅，左上、右下各贴斜角浅粉半透明胶带，只写一句结论或避坑点。
- 逐张打开 PNG，逐字对照中英文、数字、符号和下标，沿箭头复算每一步，核对正式题面和标程的样例、参数名、分支与结果。检查框内文字、连线与留白。错字、乱码、越界、穿字、遮挡或逻辑不一致都要重画。独立 QA 查原图和 WebP，记录核对依据，不允许仅凭命令退出成功签字。

## 本地制作

运行 finish 完成正文和测试校验后，在任务目录下新建 diagrams，放在 problem 之外。安装 Pillow、Playwright 和本机 Edge。plan.json 例子如下，换成当前题的真实内容。

~~~json
[{"kind":"sol","title":"重叠窗口如何向前移动","caption":"窗口起点依次为 0、2、4","note":"每次前进窗口长度减去重叠长度，最后一个窗口覆盖到末尾。"}]
~~~

题面图用 stmt。同类型单张的本地文件名用 sol 或 stmt，多张用 sol_1、sol_2 等。可用 anchor 精确指定正文中唯一的一行标题（如 ## T1），紧跟该行插图。不要把占位图、源码或本地绝对路径写进题包。

### A · 本地 HTML 和 SVG（推荐）

将任务专用、可信的 SVG 中间区片段写入 sol.svg，坐标 x=38～1642、y=164～735。不要写外层 svg、脚本或外链。使用模板的 box、line、mono 类，分别用于边框、带箭头的路径、等宽文本。模板负责纸底、标题和便签。运行以下命令导出单页 HTML 与 PNG。

~~~text
python scripts/diagram.py render --job 任务目录
~~~

### B · 本机生图

概念及架构图也可用 image_gen 等工具，按下列提示替换两处方括号，保存为同名 1680 × 945 PNG，验收标准相同。

> 16:9 landscape technical diagram in a fresh, clean, light pastel hand-drawn sketch / bullet-journal style. Warm cream off-white dotted grid notebook background (#FBF8F1), soft pastel fills (sky blue #DCEEFF, mint green #DFF6E8, soft peach #FFE8D6, blush pink #FCE4EC, butter yellow #FFF1B8), clean thin dark-charcoal hand-drawn marker outlines (#222222), generous whitespace. Top centered bold Chinese title with 3 small yellow sparkle rays on both sides and a soft coral hand-drawn underline. Middle area shows [本题具体图解结构、真实样例数值与箭头流向]. Bottom warm yellow hand-drawn sticky-note banner taped at top-left and bottom-right corners with pastel pink washi tape, containing one key takeaway sentence: "[一句核心结论]". High-contrast crisp legible Chinese typography, zero garbled characters, zero overlap, no dark background.

## 目检后编码和上传

~~~text
python scripts/diagram.py approve-png --job 任务目录 --reviewer 实际验收人
python scripts/publish.py --job 任务目录 --stage-only
~~~

第一步只在 PNG 目检通过后执行。WebP 固定 quality=82，每张 120～350 KB，超限调整画面后重验，禁止填充垃圾数据。核验 WebP 清晰度和体积。题包、图片和图注签名须一致。分配 PID 后保存 sol_&lt;PID&gt;.png 和 sol_&lt;PID&gt;.webp，题面用 stmt_&lt;PID&gt;，多张为 sol_&lt;PID&gt;_1.webp、sol_&lt;PID&gt;_2.webp 等。

批量和直接 MCP 上传同样执行以下步骤。

1. 题目隐藏创建后调用 oj_upload_problem_attachments，domainId 为 system，pid 为实际 PID，files 为包含 name 和 base64 的数组，overwrite 为 true。核对 uploadedFiles 全部命中、无失败或跳过，使用 oj_list_problem_attachments 核对 files。
2. 题解的 ## 解题思路 开头或核心步骤处插入 ![一句话原理图注](file://sol_P0368.webp)，用实际 PID 和图注。调用 oj_upload_problem_solution。题面另用 file://stmt_P0368.webp 和 oj_upload_problem_statement。禁止本地盘符与硬编码外链。再次列附件并回读两份 Markdown，比对图注、引用和正文。
3. 在有权限的 OJ 题目页面打开题解及有图的题面，分别用桌面与手机视口查看全部图，核对实际加载、无裂图、不裁切、文字与箭头清晰。保存真实截图 diagrams/&lt;PID&gt;-desktop.png 和 diagrams/&lt;PID&gt;-mobile.png，多图可保留补充截图。未登录或不能验证时标记待验收，保持隐藏。通过后才运行下方命令，再按用户授权公开或预约。

~~~text
python scripts/diagram.py approve-pages --job 任务目录 --reviewer 实际验收人
~~~

上传失败保留回执，续传前查附件和题解。图片变化需重做 PNG 和双端验收。不得用本地预览替代 OJ 页面验收。
